"""Primary database connection and session management.

Uses SUPABASE_DB_URL as the single source of truth for all SQLAlchemy
connections.  Set it in backend/.env:

    SUPABASE_DB_URL=postgresql://postgres.[ref]:[password]@aws-N-[region].pooler.supabase.com:6543/postgres

The engine is synchronous (psycopg2) to match existing API routes.
"""
import logging
from sqlalchemy import create_engine, text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from .config import settings

logger = logging.getLogger(__name__)

engine = create_engine(
    settings.SUPABASE_DB_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    pool_recycle=1800,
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
