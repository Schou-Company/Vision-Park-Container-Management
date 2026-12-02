"""CSV export for Excel "From Web" (the preferred route for Excel/Power BI is the reporting views in
Postgres; this is the fallback when a direct DB connection isn't possible).

    /api/export/containers.csv?from=2026-01-01&to=2026-02-01&key=<EXPORT_API_KEY>

Signed-in management users can call it without a key.
"""
import csv
import hmac
import io
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import current_user
from ..config import get_settings
from ..db import get_db
from ..domain import emptying_hours
from ..models import Container
from . import serializers as ser

router = APIRouter(prefix="/api/export")

COLUMNS = ["id", "Title", "container_number", "status", "status_id", "forwarder", "incoming_notes", "requested_gate",
           "gate", *ser.TS_FIELDS, "started_emptying_user", "finished_emptying_user", "number_of_people",
           "loading_type", "emptying_method", "unload_date", "source", "emptying_hours"]


def _authorised(request: Request, key: str | None) -> None:
    s = get_settings()
    if key and s.export_api_key and hmac.compare_digest(key, s.export_api_key):
        return
    user = current_user(request)
    if not user.has("management"):
        raise HTTPException(403, "Needs role: management")


@router.get("/containers.csv")
def containers_csv(request: Request, key: str | None = None, since: datetime | None = Query(None, alias="from"),
                   until: datetime | None = Query(None, alias="to"), db: Session = Depends(get_db)):
    _authorised(request, key)
    stmt = select(Container).order_by(Container.dropped_by_forwarder)
    if since:
        stmt = stmt.where(Container.dropped_by_forwarder >= since)
    if until:
        stmt = stmt.where(Container.dropped_by_forwarder < until)

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, extrasaction="ignore", delimiter=";")
    w.writeheader()
    for c in db.scalars(stmt).yield_per(500):
        row = ser.container(c)
        h = emptying_hours(c.started_emptying, c.emptying_paused, c.emptying_resumed, c.finished_emptying) \
            if c.finished_emptying else None
        row["emptying_hours"] = f"{h:.2f}".replace(".", ",") if h is not None else ""
        w.writerow(row)
    data = "﻿" + buf.getvalue()  # BOM so Excel opens it as UTF-8
    return StreamingResponse(iter([data]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="containers.csv"'})
