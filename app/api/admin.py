"""Admin: business settings and the staff list."""
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import events, settings_store
from ..auth import Principal, current_user, require
from ..db import get_db
from ..models import Staff

router = APIRouter(prefix="/api")


@router.get("/settings", dependencies=[Depends(require("admin"))])
def get_settings_all(db: Session = Depends(get_db)):
    return {"values": settings_store.get_all(db), "defaults": settings_store.DEFAULTS}


@router.put("/settings/{key}")
def put_setting(key: str, value: Any = Body(...), db: Session = Depends(get_db),
                user: Principal = Depends(require("admin"))):
    default = settings_store.DEFAULTS.get(key)
    if default is None:
        raise HTTPException(404, f"Unknown setting {key}")
    if type(value) is not type(default) and not (isinstance(default, (int, float)) and isinstance(value, (int, float))):
        raise HTTPException(400, f"{key} must be a {type(default).__name__}")
    settings_store.put(db, key, value, user.username)
    db.commit()
    events.publish("config")
    return {"key": key, "value": value}


class StaffBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    active: bool = True


@router.get("/staff")
def list_staff(all: bool = False, db: Session = Depends(get_db), _: Principal = Depends(current_user)):
    stmt = select(Staff).order_by(Staff.name)
    if not all:
        stmt = stmt.where(Staff.active.is_(True))
    return [{"id": s.id, "name": s.name, "active": s.active} for s in db.scalars(stmt)]


@router.post("/staff", dependencies=[Depends(require("admin"))])
def add_staff(body: StaffBody, db: Session = Depends(get_db)):
    if db.scalar(select(Staff.id).where(Staff.name == body.name.strip())):
        raise HTTPException(409, "Name already exists")
    s = Staff(name=body.name.strip(), active=body.active)
    db.add(s)
    db.commit()
    return {"id": s.id, "name": s.name, "active": s.active}


@router.put("/staff/{sid}", dependencies=[Depends(require("admin"))])
def edit_staff(sid: int, body: StaffBody, db: Session = Depends(get_db)):
    s = db.get(Staff, sid)
    if s is None:
        raise HTTPException(404, "Not found")
    s.name, s.active = body.name.strip(), body.active
    db.commit()
    return {"id": s.id, "name": s.name, "active": s.active}
