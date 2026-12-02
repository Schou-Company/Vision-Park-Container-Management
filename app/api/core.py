"""Bootstrap, live state, live events, health."""
import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .. import events, settings_store
from ..auth import Principal, current_user, require
from ..config import get_settings
from ..db import get_db
from ..domain import S
from ..models import Container, Gate, IntakeDocument
from ..services import intake, mailer
from . import serializers as ser
from .gates import gate_sort_key

router = APIRouter(prefix="/api")


@router.get("/auth-config")
def auth_config():
    """Public: what the browser needs to start the Keycloak sign-in."""
    s = get_settings()
    return {"issuer": s.keycloak_issuer.rstrip("/"), "clientId": s.keycloak_client_id, "scope": s.keycloak_scope,
            "authDisabled": s.auth_disabled}


@router.get("/me")
def me(user: Principal = Depends(current_user)):
    return {"username": user.username, "name": user.name, "email": user.email, "roles": sorted(user.roles)}


@router.get("/config")
def config(db: Session = Depends(get_db), user: Principal = Depends(current_user)):
    s = get_settings()
    cfg = settings_store.get_all(db)
    out = {k: cfg[k] for k in settings_store.PUBLIC_KEYS}
    if not user.has("admin"):  # recipients only matter to admins; the driver view only needs the photo recipients
        out["emails"] = {"notFullyLoadedPhoto": cfg["emails"]["notFullyLoadedPhoto"]}
    out.update(emailMode=s.email_mode, emailRedirectTo=s.email_redirect_to or user.email or "",
               documentationUrl=s.documentation_url, intakeMode=s.intake_mode)
    return out


@router.get("/state")
def state(db: Session = Depends(get_db), _: Principal = Depends(current_user)):
    containers = db.scalars(select(Container).where(Container.status != S.RETURNED)).all()
    gates = sorted(db.scalars(select(Gate).where(Gate.active.is_(True))).all(), key=lambda g: gate_sort_key(g.title))
    review = db.scalar(select(func.count()).select_from(IntakeDocument).where(IntakeDocument.status == "needs_review"))
    return {"containers": [ser.container(c) for c in containers], "gates": [ser.gate(g) for g in gates],
            "needsReview": review or 0}


@router.get("/events")
async def stream(request: Request, _: Principal = Depends(current_user)):
    """Server-Sent Events: a small message on every change; clients re-fetch /api/state."""
    q = events.subscribe()

    async def gen():
        try:
            yield "retry: 5000\n\n"
            while not await request.is_disconnected():
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=25)
                    yield f"data: {msg}\n\n"
                except TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            events.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/health")
def health(db: Session = Depends(get_db), user: Principal = Depends(require("management"))):
    s = get_settings()
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False
    review = db.scalar(select(func.count()).select_from(IntakeDocument).where(IntakeDocument.status == "needs_review"))
    out = {
        "database": {"ok": db_ok, "backend": "postgresql" if s.is_postgres else "sqlite", "schema": s.db_schema},
        "intake": {"mode": s.intake_mode, "mailbox": s.intake_mailbox, "graphConfigured": s.graph_configured,
                   "llmConfigured": s.llm_configured, "needsReview": review or 0, **intake.status_info},
        "email": {"mode": s.email_mode, "sender": s.mail_sender, "redirectTo": s.email_redirect_to},
        "auth": {"issuer": s.keycloak_issuer, "clientId": s.keycloak_client_id, "disabled": s.auth_disabled},
        "user": {"username": user.username, "roles": sorted(user.roles)},
    }
    if user.has("admin"):
        out["recentEmails"] = [{"what": m.what, "to": m.to, "subject": m.subject} for m in list(mailer.sent_log)[-20:]]
    return out


@router.post("/test-email")
def test_email(user: Principal = Depends(require("admin"))):
    to = get_settings().email_redirect_to or user.email
    if not to:
        return {"warning": "No email address on your account and no EMAIL_REDIRECT_TO set"}
    w = mailer.send(mailer.Mail("Test", [to], "Vision Park test email", "<p>Email from the Vision Park app works.</p>"),
                    user.email)
    return {"warning": w, "to": to}
