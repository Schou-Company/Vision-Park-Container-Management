"""One-time (re-runnable) import of the SharePoint era into the database.

    python -m scripts.import_legacy --csv-dir "<...>/delivered_containers/sharepoint_containerlist_archive" \
                                    --sharepoint --pdf-dir "<...>/delivered_containers/processed" [--dry-run]

Sources, lowest to highest priority (a later source overwrites an earlier one for the same PO + container):
  1. --csv-dir     daily CSV snapshots of finished containers (columns matched by NAME; layouts vary)
  2. --sharepoint  vision_park_container_list_archive, then vision_park_container_list (the live list),
                   plus vision_park_gate_list. Uses Graph app-only with Sites.Read.All
                   (SP_TENANT_ID / SP_CLIENT_ID / SP_CLIENT_SECRET, falling back to GRAPH_*).
  3. --pdf-dir     archived receipt PDFs: parsed and stored as intake documents (+ customer drops ->
                   external_orders); linked to containers. Use --copy-pdfs to copy the files into DATA_DIR.

Rows created by the new app itself (source email/manual) are never overwritten. Run it again at
cutover to pick up the last changes made in SharePoint.
"""
import argparse
import csv
import hashlib
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import msal  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.domain import ALL_STATUSES, SID, S, canon_gate_status, canon_status, expected_gate_state  # noqa: E402
from app.models import Container, ExternalOrder, Gate, IntakeDocument  # noqa: E402
from app.parsers import parse_pdf  # noqa: E402
from app.parsers.normalize import norm_container, norm_forwarder, norm_order  # noqa: E402
from app.services.intake import store_pdf  # noqa: E402

GRAPH = "https://graph.microsoft.com/v1.0"
TS_FIELDS = ["dropped_by_forwarder", "requested_transfer", "driving_to_gate", "placed_at_gate", "started_emptying",
             "emptying_paused", "emptying_resumed", "finished_emptying", "picked_from_gate", "dropped_for_return"]
TEXT_FIELDS = ["requested_gate", "gate", "started_emptying_user", "finished_emptying_user", "loading_type",
               "emptying_method", "incoming_notes"]
# old name -> our name (SharePoint internal "emptied" is displayed as "finished_emptying")
ALIASES = {"emptied": "finished_emptying", "Title": "order_number", "title": "order_number"}

stats = Counter()


def ts(v):
    if v in (None, ""):
        return None
    try:
        d = datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
    except ValueError:
        stats["bad timestamp"] += 1
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def clean_row(raw: dict) -> dict | None:
    """SharePoint-ish row (CSV or Graph fields) -> our column values."""
    r = {ALIASES.get(k, k): v for k, v in raw.items()}
    order, cont = norm_order(r.get("order_number")), norm_container(r.get("container_number"))
    if not order or not cont:
        stats["skipped: no PO or container"] += 1
        return None
    status = canon_status(r.get("status")) or S.READY
    if status not in ALL_STATUSES:
        stats[f"unknown status {status!r} -> kept as is"] += 1
    out = {
        "order_number": order[:32],
        "container_number": cont[:32],
        "status": status,
        "status_id": str(r.get("status_id") or SID.get(status, "")).split(".")[0][:4],
        "forwarder": norm_forwarder(r.get("forwarder")),
        "legacy_ref": str(r.get("ID") or r.get("id") or r.get("original_email_id") or "")[:200] or None,
    }
    for f in TS_FIELDS:
        out[f] = ts(r.get(f))
    for f in TEXT_FIELDS:
        v = r.get(f)
        out[f] = None if v in (None, "") else str(v).strip()
    try:
        out["number_of_people"] = int(float(r["number_of_people"])) if r.get("number_of_people") not in (None, "") else None
    except (TypeError, ValueError):
        out["number_of_people"] = None
    return out


def upsert(db, row: dict, label: str, overwrite_app_rows: bool) -> None:
    c = db.scalar(select(Container).where(Container.order_number == row["order_number"],
                                          Container.container_number == row["container_number"]))
    if c is None:
        db.add(Container(source="legacy_import", **row))
        stats[f"{label}: inserted"] += 1
        return
    if c.source != "legacy_import" and not overwrite_app_rows:
        stats[f"{label}: kept app row"] += 1
        return
    for k, v in row.items():
        if v is not None or k in TS_FIELDS:  # later sources win, including cleared timestamps
            setattr(c, k, v)
    stats[f"{label}: updated"] += 1


# ---------- sources ----------

def from_csv(db, folder: Path, overwrite: bool) -> None:
    files = sorted(folder.glob("*.csv"))
    for f in files:
        with f.open(encoding="utf-8-sig", newline="") as fh:
            for raw in csv.DictReader(fh):
                if row := clean_row(raw):
                    upsert(db, row, "csv", overwrite)
    db.flush()
    print(f"CSV: {len(files)} files")


class SharePoint:
    def __init__(self):
        s = get_settings()
        tenant = os.getenv("SP_TENANT_ID") or s.graph_tenant_id
        client = os.getenv("SP_CLIENT_ID") or s.graph_client_id
        secret = os.getenv("SP_CLIENT_SECRET") or s.graph_client_secret
        if not (tenant and client and secret):
            raise SystemExit("Set SP_TENANT_ID / SP_CLIENT_ID / SP_CLIENT_SECRET (app with Sites.Read.All)")
        app = msal.ConfidentialClientApplication(client, client_credential=secret,
                                                 authority=f"https://login.microsoftonline.com/{tenant}")
        tok = app.acquire_token_for_client(scopes=["https://graph.microsoft.com/.default"])
        if "access_token" not in tok:
            raise SystemExit(f"Graph auth failed: {tok.get('error_description')}")
        self.http = httpx.Client(headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=120)
        host = os.getenv("SP_SITE_HOST", "schoucompany.sharepoint.com")
        path = os.getenv("SP_SITE_PATH", "/sites/SC-INTERNTSUPPLY")
        self.site = self.get(f"{GRAPH}/sites/{host}:{path}")["id"]

    def get(self, url):
        r = self.http.get(url)
        r.raise_for_status()
        return r.json()

    def items(self, list_name: str) -> list[dict]:
        """Items with fields keyed by DISPLAY name (so field_1 -> area etc.)."""
        base = f"{GRAPH}/sites/{self.site}/lists/{list_name}"
        cols = self.get(f"{base}/columns?$top=200")["value"]
        by_internal = {c["name"]: c["displayName"] for c in cols}
        out, url = [], f"{base}/items?$expand=fields&$top=500"
        while url:
            page = self.get(url)
            for it in page["value"]:
                f = {by_internal.get(k, k): v for k, v in it["fields"].items()}
                f["ID"] = it["id"]
                out.append(f)
            url = page.get("@odata.nextLink")
        return out


def from_sharepoint(db, overwrite: bool) -> None:
    sp = SharePoint()
    for name in ("vision_park_container_list_archive", "vision_park_container_list"):
        try:
            rows = sp.items(name)
        except httpx.HTTPStatusError as e:
            print(f"  {name}: {e.response.status_code} - skipped")
            continue
        for raw in rows:
            if row := clean_row(raw):
                upsert(db, row, name, overwrite)
        db.flush()
        print(f"SharePoint {name}: {len(rows)} items")
    gates = sp.items("vision_park_gate_list")
    for g in gates:
        title = str(g.get("Title") or "").strip()
        if not title:
            continue
        gate = db.scalar(select(Gate).where(Gate.title == title)) or Gate(title=title)
        gate.area = (g.get("area") or "").strip() or None
        gate.status = canon_gate_status(g.get("gate_status")) or "empty"
        gate.container = (g.get("container") or "").strip()
        gate.timestamp = ts(g.get("timestamp"))
        gate.comment = (g.get("comment") or "").strip()
        db.add(gate)
        stats["gates imported"] += 1
    db.flush()
    print(f"SharePoint gates: {len(gates)}")


def from_pdfs(db, folder: Path, copy: bool) -> None:
    s = get_settings()
    files = sorted(folder.glob("*.pdf"))
    for i, f in enumerate(files, 1):
        try:
            data = f.read_bytes()
        except OSError as e:
            stats["pdf unreadable (OneDrive placeholder?)"] += 1
            print(f"  cannot read {f.name}: {e}")
            continue
        sha = hashlib.sha256(data).hexdigest()
        if db.scalar(select(IntakeDocument.id).where(IntakeDocument.sha256 == sha)):
            stats["pdf already imported"] += 1
            continue
        when = datetime.fromtimestamp(f.stat().st_mtime, timezone.utc)
        res = parse_pdf(data, use_llm=False)
        doc = IntakeDocument(file_name=f.name, sha256=sha, parser=res.parser, received_at=when,
                             stored_path=store_pdf(s, f.name, data, when) if copy else None,
                             extracted={"orders": [o.to_json() for o in res.orders], "complete": res.complete,
                                        "problems": res.problems, "imported": True},
                             status="legacy")
        db.add(doc)
        db.flush()
        for o in res.orders:
            if not o.valid:
                continue
            if o.is_schou:
                c = db.scalar(select(Container).where(Container.order_number == o.order_number,
                                                      Container.container_number == o.container_number))
                if c is not None:
                    c.intake_document_id = c.intake_document_id or doc.id
                    c.unload_date = c.unload_date or o.unload_date
                    stats["pdf linked to container"] += 1
            elif not db.scalar(select(ExternalOrder.id).where(ExternalOrder.order_number == o.order_number,
                                                              ExternalOrder.container_number == o.container_number)):
                db.add(ExternalOrder(document_id=doc.id, order_number=o.order_number,
                                     container_number=o.container_number, note=o.note, forwarder=o.forwarder,
                                     delivery_address=o.delivery_address, unload_date=o.unload_date, received_at=when))
                stats["external orders"] += 1
        stats["pdfs imported"] += 1
        if i % 500 == 0:
            db.flush()
            print(f"  {i}/{len(files)} PDFs")


def ensure_gates_and_recompute(db) -> None:
    """Create gates from the kiosk layout if none exist, then align gate status with the containers."""
    from app import settings_store
    if not db.scalar(select(Gate.id).limit(1)):
        for col in settings_store.get(db, "kioskColumns"):
            for t in col:
                db.add(Gate(title=t, status="empty", container=""))
                stats["gates created from kiosk layout"] += 1
        db.flush()
    active = list(db.scalars(select(Container).where(Container.status != S.RETURNED)))
    for g in db.scalars(select(Gate)):
        if g.status == "BLOCKED":
            continue
        st, cont = expected_gate_state(g.title, active)
        if (st, cont) != (g.status, g.container or ""):
            g.status, g.container = st, cont
            stats["gates corrected from containers"] += 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv-dir", type=Path)
    ap.add_argument("--sharepoint", action="store_true")
    ap.add_argument("--pdf-dir", type=Path)
    ap.add_argument("--copy-pdfs", action="store_true", help="copy PDFs into DATA_DIR so they can be opened in the app")
    ap.add_argument("--overwrite-app-rows", action="store_true", help="also overwrite rows created by the new app")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not (a.csv_dir or a.sharepoint or a.pdf_dir):
        ap.error("give at least one source")

    with SessionLocal() as db:
        if a.csv_dir:
            from_csv(db, a.csv_dir, a.overwrite_app_rows)
        if a.sharepoint:
            from_sharepoint(db, a.overwrite_app_rows)
        if a.pdf_dir:
            from_pdfs(db, a.pdf_dir, a.copy_pdfs)
        ensure_gates_and_recompute(db)
        total = db.query(Container).count()
        by_status = Counter(s for (s,) in db.query(Container.status))
        if a.dry_run:
            db.rollback()
            print("\nDRY RUN - nothing saved")
        else:
            db.commit()
    print("\n".join(f"{k:45} {v}" for k, v in sorted(stats.items())))
    print(f"\ncontainers in database: {total}")
    print("\n".join(f"  {k:30} {v}" for k, v in by_status.most_common()))


if __name__ == "__main__":
    main()
