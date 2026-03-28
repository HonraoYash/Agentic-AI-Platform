"""Supabase PostgreSQL database connection.

This module provides a completely independent SQLAlchemy engine and session
factory that connects directly to Supabase PostgreSQL.  It is SEPARATE from
the existing `database.py` (SQLite / legacy agent-tool schema) so the running
app is never disrupted.

Usage
-----
- Import ``SupabaseBase`` when defining workspace-scoped models.
- Use ``get_supabase_db`` as a FastAPI dependency for workspace routes.
- Use ``supabase_session()`` as a context manager in services.

Configuration
-------------
Set ``SUPABASE_DB_URL`` in ``backend/.env``.

Session Pooler URL (recommended for web apps):
    postgresql://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:6543/postgres

Direct connection URL (for migrations / long-lived processes):
    postgresql://postgres:<password>@db.<ref>.supabase.co:5432/postgres
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Declarative base — all workspace-scoped models inherit from this.
# Kept separate from the legacy ``Base`` in database.py to prevent any
# accidental cross-contamination of the two schemas.
# ---------------------------------------------------------------------------

class SupabaseBase(DeclarativeBase):
    """Base class for all Supabase / workspace-scoped SQLAlchemy models."""
    pass


# ---------------------------------------------------------------------------
# Engine construction
# ---------------------------------------------------------------------------

def _build_engine():
    db_url = settings.SUPABASE_DB_URL
    if not db_url:
        logger.warning(
            "SUPABASE_DB_URL is not set in .env — workspace features and recipe "
            "execution will not persist to Supabase until this is configured."
        )
        return None

    # psycopg2 needs ?sslmode=require for Supabase; add it if the user omitted it.
    if "sslmode" not in db_url and "pooler.supabase.com" in db_url:
        connector = "&" if "?" in db_url else "?"
        db_url = f"{db_url}{connector}sslmode=require"

    engine = create_engine(
        db_url,
        pool_pre_ping=True,       # drop stale connections transparently
        pool_size=5,              # keep 5 persistent connections
        max_overflow=10,          # allow 10 extra under load
        pool_recycle=1800,        # recycle connections every 30 min
        echo=False,               # set True temporarily for SQL debug
    )

    # Verify connectivity at startup (fail loudly rather than silently).
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        logger.info("Supabase PostgreSQL connection established successfully.")
    except Exception as exc:  # pragma: no cover
        logger.error("Failed to connect to Supabase: %s", exc)
        return None

    return engine


_engine = _build_engine()
_SessionFactory: sessionmaker | None = (
    sessionmaker(bind=_engine, autocommit=False, autoflush=False)
    if _engine
    else None
)


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def supabase_engine():
    """Return the underlying SQLAlchemy engine (may be None if not configured)."""
    return _engine


def is_supabase_ready() -> bool:
    """True when the Supabase connection is configured and healthy."""
    return _engine is not None


def get_supabase_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a Supabase DB session.

    Raises RuntimeError when SUPABASE_DB_URL is not configured so the
    caller gets a clear 500 rather than a confusing AttributeError.
    """
    if not _SessionFactory:
        raise RuntimeError(
            "Supabase DB is not configured. "
            "Add SUPABASE_DB_URL to backend/.env and restart the server."
        )
    db: Session = _SessionFactory()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def supabase_session() -> Generator[Session, None, None]:
    """Context-manager version for use inside services (non-FastAPI code).

    Example::

        with supabase_session() as db:
            workspace = db.get(Workspace, DEFAULT_WORKSPACE_ID)
    """
    if not _SessionFactory:
        raise RuntimeError(
            "Supabase DB is not configured. "
            "Add SUPABASE_DB_URL to backend/.env and restart the server."
        )
    db: Session = _SessionFactory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
