"""JSON shapes sent to the browser.

Field names deliberately match the old SharePoint/web-app names (Title, gate_status, ...) so the
existing views work unchanged. `Title` = PO/order number on containers, gate name on gates.
"""
from datetime import datetime

from ..domain import as_utc
from ..models import Container, Gate, IntakeDocument

TS_FIELDS = ["dropped_by_forwarder", "requested_transfer", "driving_to_gate", "placed_at_gate", "started_emptying",
             "emptying_paused", "emptying_resumed", "finished_emptying", "picked_from_gate", "dropped_for_return"]


def iso(d: datetime | None) -> str | None:
    d = as_utc(d)
    return d.strftime("%Y-%m-%dT%H:%M:%SZ") if d else None


def container(c: Container) -> dict:
    out = {
        "id": str(c.id),
        "Title": c.order_number,
        "container_number": c.container_number,
        "status": c.status,
        "status_id": c.status_id,
        "requested_gate": c.requested_gate or "",
        "gate": c.gate or "",
        "forwarder": c.forwarder or "",
        "incoming_notes": c.incoming_notes or "",
        "started_emptying_user": c.started_emptying_user,
        "finished_emptying_user": c.finished_emptying_user,
        "number_of_people": c.number_of_people,
        "loading_type": c.loading_type,
        "emptying_method": c.emptying_method,
        "unload_date": c.unload_date.isoformat() if c.unload_date else None,
        "source": c.source,
        "intake_document_id": c.intake_document_id,
    }
    for f in TS_FIELDS:
        out[f] = iso(getattr(c, f))
    return out


def gate(g: Gate) -> dict:
    return {
        "id": str(g.id),
        "Title": g.title,
        "area": g.area or "",
        "gate_status": g.status,
        "container": g.container or "",
        "timestamp": iso(g.timestamp),
        "comment": g.comment or "",
    }


def document(d: IntakeDocument) -> dict:
    return {
        "id": d.id,
        "file_name": d.file_name,
        "parser": d.parser,
        "status": d.status,
        "extracted": d.extracted,
        "error": d.error,
        "received_at": iso(d.received_at),
        "created_at": iso(d.created_at),
        "reviewed_by": d.reviewed_by,
        "reviewed_at": iso(d.reviewed_at),
        "subject": d.message.subject if d.message else None,
        "sender": d.message.sender if d.message else None,
    }
