"""Statuses and pure helpers. Ported from the web app's model.js so both sides agree."""
from datetime import datetime, timezone


class S:  # container statuses (same strings as the old SharePoint list)
    REQUESTED_TRANSFER = "Requested transfer"
    EMPTIED = "Emptied"
    READY = "Ready"
    DRIVING_TO = "Driving to gate"
    DRIVING_FROM = "Driving from gate"
    PAUSED = "Emptying paused"
    BEING_EMPTIED = "Being emptied"
    PLACED = "Placed at gate"
    RETURNED = "Dropped for empty return"


ALL_STATUSES = [v for k, v in vars(S).items() if not k.startswith("_")]

# status_id values written by the Power App (also used as sort order).
SID = {
    S.REQUESTED_TRANSFER: "1",
    S.EMPTIED: "2",
    S.READY: "3",
    S.DRIVING_TO: "4",
    S.DRIVING_FROM: "5",
    S.PAUSED: "6",
    S.BEING_EMPTIED: "7",
    S.PLACED: "8",
    S.RETURNED: "9",
}


class G:  # gate statuses
    EMPTY = "empty"
    DRIVING_TO = "driving to gate"
    OCCUPIED = "occupied"
    BEING_EMPTIED = "Being emptied"
    READY_PICKUP = "Ready for pickup"
    BLOCKED = "BLOCKED"


ALL_GATE_STATUSES = [v for k, v in vars(G).items() if not k.startswith("_")]

ACTIVE_STATUSES = [s for s in ALL_STATUSES if s != S.RETURNED]


def _canon(values: list[str]):
    m = {v.lower(): v for v in values}
    return lambda v: "" if v is None else m.get(str(v).strip().lower(), str(v).strip())


canon_status = _canon(ALL_STATUSES)
canon_gate_status = _canon(ALL_GATE_STATUSES)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def as_utc(d: datetime | None) -> datetime | None:
    """SQLite drops tzinfo; Postgres keeps it. Always hand out aware UTC datetimes."""
    if d is None:
        return None
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def expected_gate_state(title: str, containers) -> tuple[str, str]:
    """What a gate's (status, container) should be, given the active containers."""
    here = [c for c in containers if c.gate == title]

    def find(*st):
        return next((c for c in here if c.status in st), None)

    if c := find(S.BEING_EMPTIED, S.PAUSED):
        return G.BEING_EMPTIED, c.container_number
    if c := find(S.EMPTIED):
        return G.READY_PICKUP, c.container_number
    if c := find(S.PLACED, S.REQUESTED_TRANSFER):
        return G.OCCUPIED, c.container_number
    if c := find(S.DRIVING_TO):
        return G.DRIVING_TO, c.container_number
    return G.EMPTY, ""


def emptying_hours(started, paused, resumed, end) -> float | None:
    """Hours spent emptying, excluding the (single) pause."""
    started, paused, resumed, end = map(as_utc, (started, paused, resumed, end))
    if not started:
        return None
    end = end or utcnow()
    secs = (end - started).total_seconds()
    if paused:
        secs -= max(0.0, ((resumed or end) - paused).total_seconds())
    return max(0.0, round(secs / 36) / 100)


def fmt_hours(h: float) -> str:
    m = int(h * 60)
    if m < 1:
        return "under a minute"
    if m < 60:
        return f"{m} min"
    hh = m // 60
    if hh < 24:
        return f"{hh} h {m % 60} min"
    return f"{hh // 24} d {hh % 24} h"
