"""Every status change. Ported from the web app's actions.js, but now server-side:

- each action runs in ONE database transaction with the container row locked (SELECT ... FOR UPDATE),
  so two devices can't act on the same container twice and container + gate never drift apart;
- each action writes a row to container_events (full history for reporting);
- emails are sent after the commit; failures come back as warnings and never undo the change.
"""
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import events, settings_store
from ..config import get_settings
from ..domain import G, S, SID, as_utc, emptying_hours, expected_gate_state, fmt_hours, utcnow
from ..models import Container, ContainerEvent, Gate
from . import mailer


class WorkflowError(Exception):
    status_code = 400


class Conflict(WorkflowError):
    status_code = 409


class NotFound(WorkflowError):
    status_code = 404


@dataclass
class Actor:
    username: str
    email: str | None = None
    staff: str | None = None  # name picked on a shared device

    @property
    def label(self) -> str:
        return self.staff or self.email or self.username


@dataclass
class Result:
    container: Container | None = None
    gate: Gate | None = None
    warnings: list[str] = field(default_factory=list)


def local_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def fmt_local(d: datetime) -> str:
    return as_utc(d).astimezone(local_tz()).strftime("%d/%m/%Y %H:%M")


# ---------- helpers ----------

def _lock(db: Session, container_id: int, allowed: list[str]) -> Container:
    c = db.execute(select(Container).where(Container.id == container_id).with_for_update()).scalar_one_or_none()
    if c is None:
        raise NotFound("Container not found")
    if c.status not in allowed:
        raise Conflict(f'{c.container_number or "This container"} is already "{c.status or "no status"}" '
                       "- someone else updated it. The screen has been refreshed.")
    return c


def _gate(db: Session, title: str | None) -> Gate | None:
    if not title:
        return None
    return db.execute(select(Gate).where(Gate.title == title).with_for_update()).scalar_one_or_none()


def _target_gate(db: Session, title: str) -> Gate:
    g = _gate(db, (title or "").strip())
    if g is None:
        raise WorkflowError(f"Gate {title!r} does not exist")
    if g.status == G.BLOCKED:
        raise Conflict(f"Gate {g.title} is blocked. {g.comment or ''}".strip())
    return g


def _patch_gate(g: Gate | None, status: str, container: str | None = None) -> None:
    if g is None:
        return
    g.status = status
    if container is not None:
        g.container = container
    g.timestamp = utcnow()


def _release(db: Session, title: str | None, container_number: str) -> None:
    """Free a gate, unless another container has been put on it in the meantime."""
    g = _gate(db, title)
    if g and g.status != G.BLOCKED and (not g.container or g.container == container_number):
        _patch_gate(g, G.EMPTY, "")


def _set_status(c: Container, status: str, **fields) -> None:
    c.status = status
    c.status_id = SID[status]
    for k, v in fields.items():
        setattr(c, k, v)


def _event(db: Session, c: Container | None, action: str, actor: Actor, from_status: str | None = None,
           gate: str | None = None, **details) -> None:
    db.add(ContainerEvent(
        container_id=c.id if c else None, gate=gate if gate is not None else (c.gate if c else None),
        action=action, from_status=from_status, to_status=c.status if c else None,
        actor=actor.username, actor_name=actor.staff, details=details or None,
    ))


def _commit(db: Session, res: Result, mails: list[mailer.Mail], actor: Actor) -> Result:
    db.commit()
    for m in mails:
        if w := mailer.send(m, actor.email):
            res.warnings.append(w)
    events.publish("changed", container_id=res.container.id if res.container else None)
    return res


# ---------- driver ----------

def drive_to_gate(db: Session, cid: int, gate: str, actor: Actor) -> Result:
    c = _lock(db, cid, [S.READY, S.REQUESTED_TRANSFER])
    prev, old_gate = c.status, c.gate
    g = _target_gate(db, gate)
    _set_status(c, S.DRIVING_TO, driving_to_gate=utcnow(), gate=g.title)
    if old_gate and old_gate != g.title:  # transfer: leaving the old gate
        _release(db, old_gate, c.container_number)
    _patch_gate(g, G.DRIVING_TO, c.container_number)
    _event(db, c, "driveToGate", actor, prev, from_gate=old_gate)
    return _commit(db, Result(c), [], actor)


def placed_at_gate(db: Session, cid: int, gate: str, actor: Actor) -> Result:
    c = _lock(db, cid, [S.DRIVING_TO])
    prev, old_gate = c.status, c.gate
    g = _target_gate(db, gate)
    _set_status(c, S.PLACED, placed_at_gate=utcnow(), gate=g.title)
    if old_gate and old_gate != g.title:  # driver changed gate on the way
        _release(db, old_gate, c.container_number)
    _patch_gate(g, G.OCCUPIED, c.container_number)
    _event(db, c, "placedAtGate", actor, prev)
    cfg = settings_store.get_all(db)
    return _commit(db, Result(c), [mailer.placed_at_gate(cfg, c.container_number, g.title)], actor)


def picked_from_gate(db: Session, cid: int, actor: Actor) -> Result:
    c = _lock(db, cid, [S.EMPTIED])
    prev = c.status
    _set_status(c, S.DRIVING_FROM, picked_from_gate=utcnow())
    _release(db, c.gate, c.container_number)
    _event(db, c, "pickedFromGate", actor, prev)
    return _commit(db, Result(c), [], actor)


def dropped_for_return(db: Session, cid: int, actor: Actor) -> Result:
    c = _lock(db, cid, [S.DRIVING_FROM])
    prev = c.status
    _set_status(c, S.RETURNED, dropped_for_return=utcnow())
    _event(db, c, "droppedForReturn", actor, prev)
    return _commit(db, Result(c), [], actor)


def not_fully_loaded_photo(db: Session, cid: int, photo: bytes, actor: Actor) -> Result:
    c = db.get(Container, cid)
    if c is None:
        raise NotFound("Container not found")
    stamp = utcnow().strftime("%Y%m%d%H%M%S")
    cfg = settings_store.get_all(db)
    _event(db, c, "notFullyLoadedPhoto", actor, c.status)
    mail = mailer.not_fully_loaded(cfg, c.container_number, c.order_number,
                                   f"{c.order_number}_{c.container_number}_{stamp}.jpg", photo)
    res = _commit(db, Result(c), [mail], actor)
    if res.warnings:  # here the email IS the action, so a failure is an error
        raise WorkflowError(res.warnings[0])
    return res


# ---------- gate ----------

def start_emptying(db: Session, cid: int, actor: Actor) -> Result:
    c = _lock(db, cid, [S.PLACED])
    prev = c.status
    _set_status(c, S.BEING_EMPTIED, started_emptying=utcnow(), started_emptying_user=actor.label)
    _patch_gate(_gate(db, c.gate), G.BEING_EMPTIED, c.container_number)
    _event(db, c, "startEmptying", actor, prev)
    return _commit(db, Result(c), [], actor)


def pause_emptying(db: Session, cid: int, actor: Actor) -> Result:
    c = _lock(db, cid, [S.BEING_EMPTIED])
    if c.emptying_paused:
        raise Conflict(f"{c.container_number} has already been paused once.")
    prev = c.status
    _set_status(c, S.PAUSED, emptying_paused=utcnow())
    _event(db, c, "pauseEmptying", actor, prev)
    return _commit(db, Result(c), [], actor)


def resume_emptying(db: Session, cid: int, actor: Actor) -> Result:
    c = _lock(db, cid, [S.PAUSED])
    prev = c.status
    _set_status(c, S.BEING_EMPTIED, emptying_resumed=utcnow())
    _event(db, c, "resumeEmptying", actor, prev)
    return _commit(db, Result(c), [], actor)


def finish_emptying(db: Session, cid: int, people: int, loading_type: str, method: str, actor: Actor) -> Result:
    cfg = settings_store.get_all(db)
    if not (1 <= int(people) <= int(cfg["maxPeople"])):
        raise WorkflowError("Number of people is out of range")
    if loading_type not in cfg["loadingTypes"] or method not in cfg["emptyingMethods"]:
        raise WorkflowError("Unknown loading type or emptying method")
    c = _lock(db, cid, [S.BEING_EMPTIED])
    prev = c.status
    finished = utcnow()
    _set_status(c, S.EMPTIED, finished_emptying=finished, number_of_people=int(people),
                loading_type=loading_type, emptying_method=method, finished_emptying_user=actor.label)
    _patch_gate(_gate(db, c.gate), G.READY_PICKUP)
    _event(db, c, "finishEmptying", actor, prev)

    mails = [mailer.container_emptied(cfg, c.container_number, c.order_number, c.gate or "", fmt_local(finished))]
    hours = emptying_hours(c.started_emptying, c.emptying_paused, c.emptying_resumed, finished)
    if hours is not None and hours > float(cfg["longEmptyingHours"]):
        mails.append(mailer.long_emptying(cfg, c.container_number, c.order_number, c.gate or "",
                                          fmt_hours(hours), bool(c.emptying_paused)))
    return _commit(db, Result(c), mails, actor)


# ---------- management ----------

def request_transfer(db: Session, cid: int, gate: str, actor: Actor) -> Result:
    c = _lock(db, cid, [S.PLACED, S.REQUESTED_TRANSFER])
    prev = c.status
    _target_gate(db, gate)
    _set_status(c, S.REQUESTED_TRANSFER, requested_gate=gate, requested_transfer=utcnow())
    _event(db, c, "requestTransfer", actor, prev, requested_gate=gate)
    return _commit(db, Result(c), [], actor)


def set_requested_gate(db: Session, cid: int, gate: str | None, actor: Actor) -> Result:
    c = _lock(db, cid, [S.READY])
    if gate and _gate(db, gate) is None:
        raise WorkflowError(f"Gate {gate!r} does not exist")
    c.requested_gate = gate or None
    _event(db, c, "setRequestedGate", actor, c.status, requested_gate=gate)
    return _commit(db, Result(c), [], actor)


def add_container(db: Session, *, number: str, po: str, arrived: date, notes: str, forwarder: str,
                  actor: Actor) -> Result:
    number, po = number.strip().upper().replace(" ", ""), po.strip().upper().replace(" ", "")
    if not number or not po:
        raise WorkflowError("Container number and PO are required")
    now_local = datetime.now(local_tz())  # chosen date + current time, like the Power App
    dropped = now_local.replace(year=arrived.year, month=arrived.month, day=arrived.day)
    c = Container(order_number=po, container_number=number, status=S.READY, status_id=SID[S.READY],
                  dropped_by_forwarder=as_utc(dropped).replace(microsecond=0), incoming_notes=(notes or "").strip(),
                  forwarder=forwarder, source="manual", legacy_ref="manually added")
    db.add(c)
    try:
        db.flush()
    except IntegrityError as e:
        db.rollback()
        raise Conflict(f"Container {number} with PO {po} already exists") from e
    _event(db, c, "addContainer", actor, None)
    return _commit(db, Result(c), [], actor)


EDIT_TEXT = ["order_number", "container_number", "forwarder", "incoming_notes", "loading_type", "emptying_method",
             "started_emptying_user", "finished_emptying_user"]
EDIT_TS = ["dropped_by_forwarder", "requested_transfer", "driving_to_gate", "placed_at_gate", "started_emptying",
           "emptying_paused", "emptying_resumed", "finished_emptying", "picked_from_gate", "dropped_for_return"]


def edit_container(db: Session, cid: int, changes: dict, actor: Actor) -> Result:
    """Correct data on a container (typos, notes, wrong timestamps). Status and gate are only changed
    through the actions above, so container and gate can't drift apart. Every change is logged."""
    c = db.execute(select(Container).where(Container.id == cid).with_for_update()).scalar_one_or_none()
    if c is None:
        raise NotFound("Container not found")
    changes = {("order_number" if k == "Title" else k): v for k, v in changes.items()}
    unknown = set(changes) - set(EDIT_TEXT) - set(EDIT_TS) - {"number_of_people"}
    if unknown:
        raise WorkflowError(f"These fields can't be edited: {', '.join(sorted(unknown))}")
    diff = {}
    for k, v in changes.items():
        if k in EDIT_TS:
            try:
                v = as_utc(datetime.fromisoformat(v.replace("Z", "+00:00"))).replace(microsecond=0) if v else None
            except (AttributeError, ValueError) as e:
                raise WorkflowError(f"{k}: not a valid date/time") from e
        elif k == "number_of_people":
            v = int(v) if v not in (None, "") else None
        else:
            v = (str(v).strip() or None) if v is not None else None
            if k in ("order_number", "container_number"):
                if not v:
                    raise WorkflowError(f"{k} can't be empty")
                v = v.upper().replace(" ", "")
        old = getattr(c, k)
        if (as_utc(old) if k in EDIT_TS else old) != v:
            diff[k] = [old.isoformat() if isinstance(old, datetime) else old,
                       v.isoformat() if isinstance(v, datetime) else v]
            setattr(c, k, v)
    if not diff:
        return Result(c)
    try:
        db.flush()
    except IntegrityError as e:
        db.rollback()
        raise Conflict(f"Another container already has PO {c.order_number} and number {c.container_number}") from e
    _event(db, c, "edit", actor, c.status, changes=diff)
    return _commit(db, Result(c), [], actor)


def _gate_by_id(db: Session, gid: int) -> Gate:
    g = db.execute(select(Gate).where(Gate.id == gid).with_for_update()).scalar_one_or_none()
    if g is None:
        raise NotFound("Gate not found")
    return g


def _active(db: Session) -> list[Container]:
    return list(db.scalars(select(Container).where(Container.status != S.RETURNED)))


def block_gate(db: Session, gid: int, reason: str, actor: Actor) -> Result:
    g = _gate_by_id(db, gid)
    g.status, g.comment, g.timestamp = G.BLOCKED, f"Block reason: {reason.strip()}", utcnow()
    _event(db, None, "blockGate", actor, gate=g.title, reason=reason)
    return _commit(db, Result(gate=g), [], actor)


def unblock_gate(db: Session, gid: int, actor: Actor) -> Result:
    """Unblocking restores what's actually at the gate instead of always "empty"."""
    g = _gate_by_id(db, gid)
    g.status, g.container = expected_gate_state(g.title, _active(db))
    g.comment, g.timestamp = "", utcnow()
    _event(db, None, "unblockGate", actor, gate=g.title)
    return _commit(db, Result(gate=g), [], actor)


def fix_gate(db: Session, gid: int, actor: Actor) -> Result:
    g = _gate_by_id(db, gid)
    g.status, g.container = expected_gate_state(g.title, _active(db))
    g.timestamp = utcnow()
    _event(db, None, "fixGate", actor, gate=g.title)
    return _commit(db, Result(gate=g), [], actor)
