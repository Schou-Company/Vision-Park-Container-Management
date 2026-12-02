import os
import tempfile
from pathlib import Path

import pytest

_tmp = Path(tempfile.mkdtemp(prefix="visionpark-test-"))
os.environ.update(
    DATABASE_URL=f"sqlite:///{(_tmp / 'test.db').as_posix()}",
    DATA_DIR=str(_tmp / "data"),
    AUTH_DISABLED="true",
    EMAIL_MODE="off",
    INTAKE_MODE="off",
    LLM_BASE_URL="",
)

from fastapi.testclient import TestClient  # noqa: E402

from app import demo_seed  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services import mailer  # noqa: E402


@pytest.fixture()
def db_reset():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    mailer.sent_log.clear()
    yield


@pytest.fixture()
def seeded(db_reset):
    with SessionLocal() as db:
        demo_seed.seed(db)
    yield


@pytest.fixture()
def client(seeded):
    with TestClient(app) as c:
        yield c
