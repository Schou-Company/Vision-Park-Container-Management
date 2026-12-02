"""Fill an EMPTY database with the demo scenario (gates, 13 containers, staff names). Development only.

    python -m scripts.seed_demo
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import demo_seed  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import Container, Gate  # noqa: E402

with SessionLocal() as db:
    if db.query(Container).count() or db.query(Gate).count():
        raise SystemExit("Database is not empty - refusing to seed demo data.")
    demo_seed.seed(db)
    print("Demo data added.")
