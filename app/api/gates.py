"""Gate management: block / unblock / fix (management) and create / edit (admin)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import require
from ..db import get_db
from ..domain import G
from ..models import Gate
from ..services import workflow as wf
from . import serializers as ser
from .deps import actor

router = APIRouter(prefix="/api/gates")


def gate_sort_key(title: str):
    try:
        return (0, float(title), title)
    except (TypeError, ValueError):
        return (1, 0.0, str(title))


class BlockBody(BaseModel):
    reason: str = Field(min_length=1, max_length=300)


class GateEdit(BaseModel):
    title: str = Field(min_length=1, max_length=20)
    area: str = ""
    active: bool = True


@router.post("/{gid}/block", dependencies=[Depends(require("management"))])
def block(gid: int, body: BlockBody, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return {"gate": ser.gate(wf.block_gate(db, gid, body.reason, a).gate)}


@router.post("/{gid}/unblock", dependencies=[Depends(require("management"))])
def unblock(gid: int, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return {"gate": ser.gate(wf.unblock_gate(db, gid, a).gate)}


@router.post("/{gid}/fix", dependencies=[Depends(require("management"))])
def fix(gid: int, db: Session = Depends(get_db), a: wf.Actor = Depends(actor)):
    return {"gate": ser.gate(wf.fix_gate(db, gid, a).gate)}


@router.get("/all", dependencies=[Depends(require("admin"))])
def all_gates(db: Session = Depends(get_db)):
    gates = sorted(db.scalars(select(Gate)).all(), key=lambda g: gate_sort_key(g.title))
    return [{**ser.gate(g), "active": g.active} for g in gates]


@router.post("", dependencies=[Depends(require("admin"))])
def create(body: GateEdit, db: Session = Depends(get_db)):
    if db.scalar(select(Gate.id).where(Gate.title == body.title)):
        raise HTTPException(409, f"Gate {body.title} already exists")
    g = Gate(title=body.title.strip(), area=body.area.strip(), status=G.EMPTY, container="", active=body.active)
    db.add(g)
    db.commit()
    return ser.gate(g)


@router.put("/{gid}", dependencies=[Depends(require("admin"))])
def edit(gid: int, body: GateEdit, db: Session = Depends(get_db)):
    g = db.get(Gate, gid)
    if g is None:
        raise HTTPException(404, "Gate not found")
    g.title, g.area, g.active = body.title.strip(), body.area.strip(), body.active
    db.commit()
    return ser.gate(g)
