"""Background jobs inside the web process (APScheduler).

On Postgres the intake job also takes an advisory lock, so even if someone accidentally runs two
containers against the same database, only one processes the mailbox at a time.
"""
import logging
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import text

from .config import get_settings
from .db import SessionLocal, engine
from .services import intake

log = logging.getLogger(__name__)
INTAKE_LOCK_ID = 7_340_001  # arbitrary, unique to this app

_scheduler: BackgroundScheduler | None = None


def intake_job() -> None:
    s = get_settings()
    if not s.is_postgres:
        intake.run_once(SessionLocal)
        return
    with engine.connect() as conn:
        if not conn.execute(text("SELECT pg_try_advisory_lock(:id)"), {"id": INTAKE_LOCK_ID}).scalar():
            log.info("intake: another instance holds the lock, skipping")
            return
        try:
            res = intake.run_once(SessionLocal)
            if res.messages:
                log.info("intake: %s", res)
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": INTAKE_LOCK_ID})


def start() -> None:
    global _scheduler
    s = get_settings()
    if s.intake_mode == "off":
        log.info("intake is off (INTAKE_MODE=off)")
        return
    if not s.graph_configured:
        log.warning("INTAKE_MODE=%s but Graph is not configured - intake disabled", s.intake_mode)
        return
    _scheduler = BackgroundScheduler(timezone="UTC")
    _scheduler.add_job(intake_job, "interval", seconds=s.intake_interval_seconds, id="intake",
                       max_instances=1, coalesce=True, next_run_time=datetime.now(timezone.utc) + timedelta(seconds=5))
    _scheduler.start()
    log.info("intake scheduled every %ss in %s mode", s.intake_interval_seconds, s.intake_mode)


def stop() -> None:
    if _scheduler:
        _scheduler.shutdown(wait=False)
