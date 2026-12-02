"""Database engine + session.

On Postgres every connection gets `search_path = <DB_SCHEMA>, public`, so tables and views are
created and read inside our own schema without hard-coding the schema name anywhere.
"""
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str | None = None, schema: str | None = None):
    s = get_settings()
    url = url or s.database_url
    schema = schema or s.db_schema
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _fk(dbapi_conn, _):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

        return engine

    engine = create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)

    @event.listens_for(engine, "connect")
    def _search_path(dbapi_conn, _):
        # Quote the identifier properly; schema comes from config, not user input, but be safe.
        safe = schema.replace('"', '""')
        with dbapi_conn.cursor() as cur:
            cur.execute(f'SET search_path TO "{safe}", public')
        dbapi_conn.commit()

    return engine


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
