"""Run the template parsers over archived PDFs and compare with history.

    python -m scripts.validate_parsers --pdfs <delivered_containers/processed> --csv <.../sharepoint_containerlist_archive>

History = (order, container) pairs from the SharePoint archive CSVs (+ the non-Schou JSON files that
sit next to the PDFs). Prints match rates and examples of every kind of disagreement.
No LLM is called.
"""
import argparse
import collections
import csv
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.parsers import parse_pdf  # noqa: E402
from app.parsers.normalize import norm_container, norm_order  # noqa: E402


def load_history(csv_dir: Path, pdf_dir: Path):
    schou: dict[str, set[str]] = collections.defaultdict(set)  # order -> containers
    notes: dict[str, set[str]] = collections.defaultdict(set)  # order -> incoming_notes (upper)
    for f in sorted(csv_dir.glob("*.csv")):
        with f.open(encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                o, c = norm_order(r.get("Title")), norm_container(r.get("container_number"))
                if o:
                    schou[o].add(c or "")
                    notes[o].add(" ".join((r.get("incoming_notes") or "").upper().split()))
    external: dict[str, set[str]] = collections.defaultdict(set)
    for f in pdf_dir.glob("*.json"):
        try:
            for e in json.loads(f.read_text(encoding="utf-8")):
                o = norm_order(e.get("orderNumber"))
                if o:
                    external[o].add(norm_container(e.get("containerNumber")) or "")
        except (ValueError, TypeError):
            pass
    return schou, external, notes


def _parse(path: str):
    try:
        data = Path(path).read_bytes()
    except OSError as e:  # e.g. OneDrive cloud-only placeholder that failed to download
        return path, "unreadable", False, [f"read error: {e}"], []
    r = parse_pdf(data, use_llm=False)
    return path, r.parser, r.complete, r.problems, [o.to_json() for o in r.orders]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdfs", required=True, type=Path)
    ap.add_argument("--csv", required=True, type=Path)
    ap.add_argument("--examples", type=int, default=8)
    ap.add_argument("--glob", default="*.pdf", help="only these PDFs, e.g. \"*Transportkvittering*\"")
    a = ap.parse_args()

    schou, external, notes = load_history(a.csv, a.pdfs)
    pdfs = sorted(str(p) for p in a.pdfs.glob(a.glob))
    stats = collections.Counter()
    examples = collections.defaultdict(list)

    def ex(kind, msg):
        stats[kind] += 1
        if len(examples[kind]) < a.examples:
            examples[kind].append(msg)

    with ProcessPoolExecutor() as pool:
        for path, parser, complete, problems, orders in pool.map(_parse, pdfs, chunksize=25):
            name = Path(path).name
            stats["pdfs"] += 1
            stats[f"parser={parser}"] += 1
            if not complete:
                ex("incomplete", f"{name}: {problems}")
                continue
            stats["complete"] += 1
            for o in orders:
                on, cn = o["order_number"], o["container_number"]
                hist = schou.get(on) if o["is_schou"] else external.get(on)
                other = external.get(on) if o["is_schou"] else schou.get(on)
                if hist is None and other is None:
                    ex("order not in history", f"{name}: {on} {cn} schou={o['is_schou']}")
                elif hist is None:
                    ex("schou/non-schou disagrees", f"{name}: {on} parsed schou={o['is_schou']} addr={o['delivery_address']}")
                elif cn in hist:
                    stats["order+container match"] += 1
                    if o["is_schou"] and notes.get(on):
                        if (o["note"] or "") in notes[on]:
                            stats["note match"] += 1
                        else:
                            ex("note differs", f"{name}: {on} parsed {o['note']!r} history {sorted(notes[on])}")
                else:
                    ex("container differs", f"{name}: {on} parsed {cn} history {sorted(hist)}")
                if o["warnings"]:
                    ex("check-digit warnings", f"{name}: {o['warnings']}")

    print("\n".join(f"{k:32} {v}" for k, v in sorted(stats.items())))
    for kind, xs in examples.items():
        print(f"\n--- {kind} ({stats[kind]})")
        print("\n".join("  " + x for x in xs))


if __name__ == "__main__":
    main()
