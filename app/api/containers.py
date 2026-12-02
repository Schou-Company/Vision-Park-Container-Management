"""Container actions (same names as the web app's actions.js) + history search."""
import base64
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..auth import require
from ..db import get_db
from ..models import Container, ContainerEvent
from ..services import workflow as wf
from . import serializers as ser
from .deps import actor

router = APIRouter(prefix="/api/containers")

DRIVER, GATE, MGMT = require("driver"), require("gate"), require("management")


class GateBody(BaseModel):
    gate: str = Field(min_length=1, max_length=20)


class OptionalGateBody(BaseModel):
    gate: str | None = Field(default=None, max_length=20)


class FinishBody(BaseModel):
    people: int
    loadingType: str
    method: str


class AddBody(BaseModel):
    number: str = Field(min_length=4, max_length=32)
    po: str = Field(min_length=4, max_length=32)
    date: date
    notes: str = ""
    forwarder: str = ""


class PhotoBody(BaseModel):
    base64: str = Field(max_length=15_000_000)


def out(r: wf.Result) -> dict:
    return {"container": ser.container(r.container) if r.container else None, "warnings": r.warnings}


@router.post("/{cid}/drive-to-gate", dependencies=[Depends(DRIVER)])
def drive_to_gate(cid: int, body: GateBody, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return out(wf.drive_to_gate(db, cid, body.gate, a))


@router.post("/{cid}/placed-at-gate", dependencies=[Depends(DRIVER)])
def placed_at_gate(cid: int, body: GateBody, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return out(wf.placed_at_gate(db, cid, body.gate, a))


@router.post("/{cid}/picked-from-gate", dependencies=[Depends(DRIVER)])
def picked_from_gate(cid: int, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return out(wf.picked_from_gate(db, cid, a))


@router.post("/{cid}/dropped-for-return", dependencies=[Depends(DRIVER)])
def dropped_for_return(cid: int, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return out(wf.dropped_for_return(db, cid, a))


@router.post("/{cid}/not-fully-loaded-photo", dependencies=[Depends(DRIVER)])
def photo(cid: int, body: PhotoBody, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    try:
        data = base64.b64decode(body.base64, validate=True)
    except ValueError as e:
        raise wf.WorkflowError("Photo is not valid base64") from e
    return out(wf.not_fully_loaded_photo(db, cid, data, a))


@router.post("/{cid}/start-emptying", dependencies=[Depends(GATE)])
def start_emptying(cid: int, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return out(wf.start_emptying(db, cid, a))


@router.post("/{cid}/pause-emptying", dependencies=[Depends(GATE)])
def pause_emptying(cid: int, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return out(wf.pause_emptying(db, cid, a))


@router.post("/{cid}/resume-emptying", dependencies=[Depends(GATE)])
def resume_emptying(cid: int, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return out(wf.resume_emptying(db, cid, a))


@router.post("/{cid}/finish-emptying", dependencies=[Depends(GATE)])
def finish_emptying(cid: int, body: FinishBody, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return out(wf.finish_emptying(db, cid, body.people, body.loadingType, body.method, a))


@router.post("/{cid}/request-transfer", dependencies=[Depends(MGMT)])
def request_transfer(cid: int, body: GateBody, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return out(wf.request_transfer(db, cid, body.gate, a))


@router.post("/{cid}/requested-gate", dependencies=[Depends(MGMT)])
def set_requested_gate(cid: int, body: OptionalGateBody, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return out(wf.set_requested_gate(db, cid, body.gate, a))


@router.post("", dependencies=[Depends(MGMT)])
def add_container(body: AddBody, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return out(wf.add_container(db, number=body.number, po=body.po, arrived=body.date, notes=body.notes,
                                forwarder=body.forwarder, actor=a))


@router.patch("/{cid}", dependencies=[Depends(MGMT)])
def edit(cid: int, changes: dict[str, Any] = Body(...), db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    """Correct fields (see workflow.EDIT_TEXT / EDIT_TS / number_of_people). Logged in the history."""
    return out(wf.edit_container(db, cid, changes, a))


@router.get("", dependencies=[Depends(MGMT)])
def search(q: str = "", status: str | None = None, since: datetime | None = Query(None, alias="from"),
           until: datetime | None = Query(None, alias="to"), limit: int = Query(200, le=2000),
           db: Session = Depends(get_db)):
    """History search, newest first (dropped_by_forwarder)."""
    stmt = select(Container)
    if q:
        like = f"%{q.strip().upper()}%"
        stmt = stmt.where(or_(Container.container_number.like(like), Container.order_number.like(like)))
    if status:
        stmt = stmt.where(Container.status == status)
    if since:
        stmt = stmt.where(Container.dropped_by_forwarder >= since)
    if until:
        stmt = stmt.where(Container.dropped_by_forwarder < until)
    rows = db.scalars(stmt.order_by(Container.dropped_by_forwarder.desc()).limit(limit)).all()
    return [ser.container(c) for c in rows]


@router.get("/{cid}/events", dependencies=[Depends(MGMT)])
def history(cid: int, db: Session = Depends(get_db)):
    rows = db.scalars(select(ContainerEvent).where(ContainerEvent.container_id == cid).order_by(ContainerEvent.at)).all()
    return [{"at": ser.iso(e.at), "action": e.action, "from": e.from_status, "to": e.to_status, "gate": e.gate,
             "actor": e.actor, "actorName": e.actor_name, "details": e.details} for e in rows]
