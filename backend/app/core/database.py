"""Primary database connection and session management.

Uses SUPABASE_DB_URL as the single source of truth for all SQLAlchemy
connections. Set it in backend/.env:

    SUPABASE_DB_URL=postgresql://postgres.[ref]:[password]@aws-N-[region].pooler.supabase.com:6543/postgres

The engine is synchronous (psycopg2) to match existing API routes.
"""
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

from .config import settings

def _build_database_url() -> str:
    """Normalize DB URL for Supabase pooler compatibility."""
    db_url = settings.SUPABASE_DB_URL.strip()
    if not db_url:
        raise RuntimeError(
            "SUPABASE_DB_URL is not configured. Add it to backend/.env."
        )

    # Supabase requires SSL; ensure local env mistakes don't break connections.
    if "pooler.supabase.com" in db_url and "sslmode=" not in db_url:
        db_url = f"{db_url}{'&' if '?' in db_url else '?'}sslmode=require"
    return db_url


engine = create_engine(
    _build_database_url(),
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    pool_recycle=120,
    pool_use_lifo=True,
    pool_timeout=30,
    connect_args={
        "connect_timeout": 10,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
        "application_name": "agentic-ai-platform",
    },
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    """FastAPI dependency — yields a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
