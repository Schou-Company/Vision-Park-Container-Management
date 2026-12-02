"""Forwarder receipt intake - replaces the Logic App `VisionPark-ContainerDrop-AI`.

Every INTAKE_INTERVAL_SECONDS:
  1. list mails in the intake mailbox from the allowed senders whose subject contains INTAKE_SUBJECT_CONTAINS
  2. skip mails already handled (idempotent on internetMessageId)
  3. for each PDF: archive it under DATA_DIR/pdf/YYYY/MM/, parse it (templates -> LLM -> review queue)
  4. Schou deliveries -> new container (status Ready) unless (order, container) already exists;
     other deliveries -> external_orders
  5. live mode: mark read + move the mail to the archive folder; on errors mark it unread and leave it

INTAKE_MODE=shadow does 1-3 (+ stores what *would* happen) but never touches the mailbox or creates
containers - use it to run side by side with the Logic App before cutover.
"""
import hashlib
import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import events, settings_store
from ..config import Settings, get_settings
from ..domain import SID, S, as_utc, utcnow
from ..models import Container, ContainerEvent, ExternalOrder, IntakeDocument, IntakeMessage
from ..parsers import ParsedOrder, parse_pdf

log = logging.getLogger(__name__)

status_info: dict = {"last_run": None, "last_error": None, "last_result": None, "running": False}
_run_lock = threading.Lock()


@dataclass
class RunResult:
    messages: int = 0
    documents: int = 0
    created: int = 0
    duplicates: int = 0
    external: int = 0
    needs_review: int = 0
    errors: list[str] = field(default_factory=list)


def _safe_name(name: str) -> str:
    return re.sub(r"[^\w.\- ]+", "_", name).strip()[:150] or "document.pdf"


def store_pdf(settings: Settings, name: str, data: bytes, when: datetime) -> str:
    rel = Path("pdf") / f"{when:%Y}" / f"{when:%m}" / f"{when:%Y%m%d_%H%M%S}_{_safe_name(name)}"
    full = Path(settings.data_dir) / rel
    full.parent.mkdir(parents=True, exist_ok=True)
    if not full.exists():
        full.write_bytes(data)
    return rel.as_posix()


def create_from_order(db: Session, o: ParsedOrder, doc: IntakeDocument, received_at: datetime | None,
                      actor: str) -> str:
    """Apply one parsed order. Returns created | duplicate | external."""
    if not o.is_schou:
        exists = db.scalar(select(ExternalOrder.id).where(ExternalOrder.order_number == o.order_number,
                                                          ExternalOrder.container_number == o.container_number))
        if not exists:
            db.add(ExternalOrder(document_id=doc.id, order_number=o.order_number, container_number=o.container_number,
                                 note=o.note, forwarder=o.forwarder, delivery_address=o.delivery_address,
                                 unload_date=o.unload_date, received_at=received_at))
        return "external"
    exists = db.scalar(select(Container.id).where(Container.order_number == o.order_number,
                                                  Container.container_number == o.container_number))
    if exists:
        return "duplicate"
    c = Container(order_number=o.order_number, container_number=o.container_number, status=S.READY,
                  status_id=SID[S.READY], forwarder=o.forwarder, incoming_notes=o.note,
                  dropped_by_forwarder=received_at or utcnow(), unload_date=o.unload_date, source="email",
                  intake_document_id=doc.id)
    db.add(c)
    db.flush()
    db.add(ContainerEvent(container_id=c.id, action="intake", to_status=S.READY, actor=actor,
                          details={"document": doc.file_name, "parser": doc.parser}))
    return "created"


def process_pdf(db: Session, name: str, data: bytes, received_at: datetime | None, mode: str,
                message: IntakeMessage | None = None, actor: str = "intake", res: RunResult | None = None) -> IntakeDocument:
    """Archive + parse + apply one PDF. Caller commits."""
    s = get_settings()
    res = res or RunResult()
    when = as_utc(received_at) or utcnow()
    sha = hashlib.sha256(data).hexdigest()
    doc = IntakeDocument(message_id=message.id if message else None, file_name=name, sha256=sha,
                         stored_path=store_pdf(s, name, data, when), received_at=when, status="error")
    db.add(doc)
    db.flush()
    res.documents += 1

    mapping = settings_store.get(db, "forwarderMapping")
    parsed = parse_pdf(data, forwarder_mapping=mapping)
    doc.parser = parsed.parser
    doc.extracted = {"orders": [o.to_json() for o in parsed.orders], "complete": parsed.complete,
                     "problems": parsed.problems}

    if not parsed.complete:
        doc.status = "needs_review" if mode == "live" else "shadow"
        doc.error = "; ".join(parsed.problems) or "incomplete extraction"
        doc.extracted = {**doc.extracted, "outcome": "needs_review"}  # new dict: JSON columns do not track in-place edits
        res.needs_review += 1
        return doc

    if mode != "live":
        # What would have happened - for comparing against the Logic App during the shadow run.
        outcome = []
        for o in parsed.orders:
            if not o.is_schou:
                outcome.append("external")
            elif db.scalar(select(Container.id).where(Container.order_number == o.order_number,
                                                      Container.container_number == o.container_number)):
                outcome.append("duplicate")
            else:
                outcome.append("created")
        doc.status = "shadow"
        doc.extracted = {**doc.extracted, "outcome": outcome}  # new dict: JSON columns do not track in-place edits
        return doc

    outcomes = [create_from_order(db, o, doc, when, actor) for o in parsed.orders]
    res.created += outcomes.count("created")
    res.duplicates += outcomes.count("duplicate")
    res.external += outcomes.count("external")
    doc.extracted = {**doc.extracted, "outcome": outcomes}  # new dict: JSON columns do not track in-place edits
    doc.status = ("created" if "created" in outcomes else "duplicate" if "duplicate" in outcomes else "non_schou")
    return doc


def _wanted(msg: dict, s: Settings) -> bool:
    sender = (msg.get("from") or {}).get("emailAddress", {}).get("address", "").lower()
    return sender in s.senders and s.intake_subject_contains.lower() in (msg.get("subject") or "").lower()


def run_once(session_factory, graph=None) -> RunResult:
    s = get_settings()
    res = RunResult()
    if s.intake_mode == "off":
        return res
    if not _run_lock.acquire(blocking=False):
        return res
    status_info["running"] = True
    try:
        if graph is None:
            from .graph_mail import graph_client
            graph = graph_client()
        since = utcnow() - timedelta(hours=s.intake_lookback_hours)
        folders = ["inbox"] + ([s.intake_archive_folder] if s.intake_mode == "shadow" else [])
        mails = []
        for f in folders:
            mails += [m for m in graph.list_messages(s.intake_mailbox, f, since) if _wanted(m, s)]

        for m in mails:
            imid = m.get("internetMessageId") or m["id"]
            with session_factory() as db:
                if db.scalar(select(IntakeMessage.id).where(IntakeMessage.internet_message_id == imid)):
                    continue
                res.messages += 1
                received = datetime.fromisoformat(m["receivedDateTime"].replace("Z", "+00:00"))
                sender = (m.get("from") or {}).get("emailAddress", {}).get("address")
                msg = IntakeMessage(graph_message_id=m["id"], internet_message_id=imid, subject=m.get("subject"),
                                    sender=sender, received_at=received, mode=s.intake_mode, status="processed")
                db.add(msg)
                db.flush()
                ok = True
                try:
                    pdfs = graph.pdf_attachments(s.intake_mailbox, m["id"])
                    if not pdfs:
                        raise RuntimeError("mail has no PDF attachment")
                    for name, data in pdfs:
                        process_pdf(db, name, data, received, s.intake_mode, msg, res=res)
                    db.commit()
                except Exception as e:  # noqa: BLE001 - record, mark unread, keep going
                    db.rollback()
                    ok = False
                    log.exception("intake failed for %s", m.get("subject"))
                    res.errors.append(f"{m.get('subject')}: {e}")
                    db.add(IntakeMessage(graph_message_id=m["id"], internet_message_id=imid, subject=m.get("subject"),
                                         sender=sender, received_at=received, mode=s.intake_mode,
                                         status="error", error=str(e)))
                    db.commit()

            if s.intake_mode == "live":
                try:
                    if ok:
                        graph.set_read(s.intake_mailbox, m["id"], True)
                        graph.move(s.intake_mailbox, m["id"], s.intake_archive_folder)
                    else:
                        graph.set_read(s.intake_mailbox, m["id"], False)
                except Exception as e:  # noqa: BLE001
                    log.warning("could not update mail state: %s", e)
                    res.errors.append(f"mailbox update failed for {m.get('subject')}: {e}")

        if res.created or res.needs_review:
            events.publish("intake", created=res.created, needs_review=res.needs_review)
        status_info["last_error"] = "; ".join(res.errors) or None
        return res
    except Exception as e:  # noqa: BLE001
        log.exception("intake run failed")
        status_info["last_error"] = str(e)
        res.errors.append(str(e))
        return res
    finally:
        status_info["last_run"] = utcnow().isoformat()
        status_info["last_result"] = res.__dict__
        status_info["running"] = False
        _run_lock.release()
