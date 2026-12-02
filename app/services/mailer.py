"""Notification emails (same texts as the Power App / web app).

Mail failures never undo a status change; they come back as warnings to the user.
EMAIL_MODE=redirect sends everything to EMAIL_REDIRECT_TO (or the acting user's email), marked [TEST].
"""
import html as _html
import logging
from collections import deque
from dataclasses import dataclass, field

from ..config import get_settings

log = logging.getLogger(__name__)
esc = _html.escape


@dataclass
class Mail:
    what: str  # short name for warnings
    to: list[str]
    subject: str
    html: str
    bcc: list[str] = field(default_factory=list)
    attachments: list[tuple[str, str, bytes]] = field(default_factory=list)  # (name, content type, bytes)


# Recent mails (as actually addressed), shown on the System page and used by tests.
sent_log: deque[Mail] = deque(maxlen=200)


def _transport():
    from .graph_mail import graph_client

    return graph_client()


def send(mail: Mail, actor_email: str | None = None) -> str | None:
    """Send one mail. Returns a warning string on failure, None on success."""
    s = get_settings()
    if s.email_mode == "off":
        log.info("[email off] %s -> %s", mail.subject, mail.to)
        sent_log.append(mail)
        return None
    to, bcc, subject, body = mail.to, mail.bcc, mail.subject, mail.html
    if s.email_mode == "redirect":
        target = s.email_redirect_to or actor_email
        if not target:
            return f'The "{mail.what}" email was not sent: EMAIL_MODE=redirect but no EMAIL_REDIRECT_TO is set.'
        body = (f'<p style="color:#8a5a00"><b>Test mode.</b> In live mode this email goes to: {esc(", ".join(to))}'
                f'{f" (bcc: {esc(chr(44).join(bcc))})" if bcc else ""}</p><hr>' + body)
        to, bcc, subject = [target], [], f"[TEST] {subject}"
    sent_log.append(Mail(mail.what, to, subject, body, bcc, mail.attachments))
    try:
        _transport().send_mail(s.mail_sender, to, subject, body, bcc=bcc, attachments=mail.attachments)
        return None
    except Exception as e:  # noqa: BLE001 - report, don't fail the action
        log.exception("mail failed: %s", mail.subject)
        return f'The "{mail.what}" email was not sent: {e}'


# ---------- templates ----------

def placed_at_gate(cfg: dict, container_number: str, gate: str) -> Mail:
    r = cfg["emails"]["placedAtGate"]
    return Mail("Placed at gate", r["to"], f"Container placed at gate - {container_number} - Gate {gate}",
                f"<p>Container {esc(container_number)} is placed at the subject gate</p>", r.get("bcc", []))


def container_emptied(cfg: dict, container_number: str, po: str, gate: str, finished_local: str) -> Mail:
    r = cfg["emails"]["containerEmptied"]
    return Mail("Container empty", r["to"], f"Container empty - {container_number} // {po} - Gate {gate} - {finished_local}",
                f"<p>Container {esc(container_number)} is placed at the usual spot or at the subject gate and can be "
                "picked up and returned to the depot!</p>", r.get("bcc", []))


def long_emptying(cfg: dict, container_number: str, po: str, gate: str, duration: str, paused: bool) -> Mail:
    r = cfg["emails"]["longEmptying"]
    return Mail("Long emptying time", r["to"], f"Long emptying time - {container_number} // {po} - Gate {gate}",
                f"<p>This container took {esc(duration)} to empty{' (pause not counted)' if paused else ''}! "
                "Please check if data is correct and make corrections if necessary!</p>", r.get("bcc", []))


def not_fully_loaded(cfg: dict, container_number: str, po: str, photo_name: str, photo: bytes) -> Mail:
    r = cfg["emails"]["notFullyLoadedPhoto"]
    return Mail("Not fully loaded photo", r["to"], f"Purchase Order: {po} Container: {container_number} - Not fully loaded",
                "<p>Attached photo</p>", r.get("bcc", []), [(photo_name, "image/jpeg", photo)])
