"""Vision Park container platform - one process: API + web app + intake worker.

Run (dev):   uvicorn app.main:app --reload
Run (prod):  see Dockerfile (alembic upgrade head && uvicorn ... --workers 1)
"""
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from . import events, scheduler
from .api import admin, containers, core, exports, gates, intake
from .config import get_settings
from .db import engine
from .services.workflow import WorkflowError

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("visionpark")
WEB_DIR = Path(__file__).resolve().parents[1] / "web"


@asynccontextmanager
async def lifespan(_: FastAPI):
    events.bind_loop(asyncio.get_running_loop())
    if settings.auth_disabled:
        log.warning("AUTH_DISABLED=true - every request is treated as an admin. Development only!")
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(title="Vision Park Containers", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.exception_handler(WorkflowError)
async def workflow_error(_: Request, e: WorkflowError):
    return JSONResponse({"detail": str(e)}, status_code=e.status_code)


@app.get("/healthz", include_in_schema=False)
def healthz():
    """Container health check: process up + database reachable."""
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"ok": True}


for r in (core.router, containers.router, gates.router, intake.router, admin.router, exports.router):
    app.include_router(r)

# The browser app. Mounted last so /api/* wins.
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
