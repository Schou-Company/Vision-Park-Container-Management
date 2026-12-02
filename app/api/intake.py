"""Intake log, the manual review queue, manual PDF upload."""
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import events
from ..auth import Principal, require
from ..config import get_settings
from ..db import SessionLocal, get_db
from ..domain import utcnow
from ..models import IntakeDocument, IntakeMessage
from ..parsers.normalize import ParsedOrder, norm_container, norm_forwarder, norm_order, upper, valid_container_format, valid_order
from ..services import intake
from . import serializers as ser

router = APIRouter(prefix="/api/intake")
MGMT = require("management")


class ReviewOrder(BaseModel):
    order_number: str = Field(min_length=1, max_length=32)
    container_number: str = Field(min_length=1, max_length=32)
    note: str | None = None
    forwarder: str | None = None
    is_schou: bool = True


class ResolveBody(BaseModel):
    orders: list[ReviewOrder] = Field(min_length=1)


def _doc(db: Session, did: int) -> IntakeDocument:
    d = db.get(IntakeDocument, did)
    if d is None:
        raise HTTPException(404, "Document not found")
    return d


@router.get("/documents")
def documents(status: str | None = None, limit: int = 100, db: Session = Depends(get_db), _: Principal = Depends(MGMT)):
    stmt = select(IntakeDocument)
    if status:
        stmt = stmt.where(IntakeDocument.status == status)
    rows = db.scalars(stmt.order_by(IntakeDocument.id.desc()).limit(min(limit, 500))).all()
    return [ser.document(d) for d in rows]


@router.get("/documents/{did}/pdf")
def pdf(did: int, db: Session = Depends(get_db), _: Principal = Depends(MGMT)):
    d = _doc(db, did)
    base = Path(get_settings().data_dir).resolve()
    path = (base / (d.stored_path or "")).resolve()
    if not d.stored_path or base not in path.parents or not path.is_file():
        raise HTTPException(404, "PDF file not available")
    return FileResponse(path, media_type="application/pdf", filename=d.file_name,
                        content_disposition_type="inline")


@router.post("/documents/{did}/resolve")
def resolve(did: int, body: ResolveBody, db: Session = Depends(get_db), user: Principal = Depends(MGMT)):
    """Manually confirmed values for a document the parsers couldn't read."""
    d = _doc(db, did)
    if d.status not in ("needs_review", "error"):
        raise HTTPException(409, f"Document is already {d.status}")
    outcomes = []
    for o in body.orders:
        po = ParsedOrder(order_number=norm_order(o.order_number), container_number=norm_container(o.container_number),
                         note=upper(o.note), forwarder=norm_forwarder(o.forwarder),
                         delivery_address="SCHOU (manual review)" if o.is_schou else "NOT SCHOU (manual review)")
        if not valid_order(po.order_number) or not valid_container_format(po.container_number):
            raise HTTPException(400, f"Check {o.order_number} / {o.container_number}: PODK + 7 digits and "
                                     "4 letters + 7 digits expected")
        outcomes.append(intake.create_from_order(db, po, d, d.received_at, user.username))
    d.parser = "manual"
    d.status = "created" if "created" in outcomes else "duplicate" if "duplicate" in outcomes else "non_schou"
    d.extracted = {**(d.extracted or {}), "manual": [o.model_dump() for o in body.orders], "outcome": outcomes}
    d.reviewed_by, d.reviewed_at = user.username, utcnow()
    db.commit()
    events.publish("changed")
    return ser.document(d)


@router.post("/documents/{did}/dismiss")
def dismiss(did: int, db: Session = Depends(get_db), user: Principal = Depends(MGMT)):
    d = _doc(db, did)
    d.status, d.reviewed_by, d.reviewed_at = "dismissed", user.username, utcnow()
    db.commit()
    events.publish("changed")
    return ser.document(d)


@router.post("/upload")
def upload(file: UploadFile = File(...), user: Principal = Depends(MGMT)):
    """Process a receipt PDF by hand (e.g. one that arrived by another route)."""
    data = file.file.read(20_000_000)
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "Not a PDF file")
    with SessionLocal() as db:
        d = intake.process_pdf(db, file.filename or "upload.pdf", data, utcnow(), "live", actor=user.username)
        db.commit()
        events.publish("changed")
        return ser.document(d)


@router.get("/messages")
def messages(limit: int = 100, db: Session = Depends(get_db), _: Principal = Depends(MGMT)):
    rows = db.scalars(select(IntakeMessage).order_by(IntakeMessage.id.desc()).limit(min(limit, 500))).all()
    return [{"id": m.id, "subject": m.subject, "sender": m.sender, "received_at": ser.iso(m.received_at),
             "processed_at": ser.iso(m.processed_at), "mode": m.mode, "status": m.status, "error": m.error,
             "documents": [{"id": d.id, "file_name": d.file_name, "status": d.status} for d in m.documents]}
            for m in rows]


@router.post("/messages/{mid}/retry", dependencies=[Depends(require("admin"))])
def retry(mid: int, db: Session = Depends(get_db)):
    """Forget a failed mail so the next intake run picks it up again (it must still be in the inbox)."""
    m = db.get(IntakeMessage, mid)
    if m is None or m.status != "error":
        raise HTTPException(409, "Only failed messages can be retried")
    db.delete(m)
    db.commit()
    return {"ok": True}


@router.post("/run", dependencies=[Depends(require("admin"))])
def run_now():
    s = get_settings()
    if s.intake_mode == "off" or not s.graph_configured:
        raise HTTPException(409, "Intake is off or Graph is not configured")
    return intake.run_once(SessionLocal).__dict__
