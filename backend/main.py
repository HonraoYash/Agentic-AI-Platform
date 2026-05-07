"""FastAPI application entry point."""
import logging
import os
import shutil

from app.platform_paths import ensure_tesseract_on_path
from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.database import engine, Base, get_db
from app.core.supabase_db import supabase_engine, SupabaseBase, is_supabase_ready
from app.api import agents, tools, chat, models, assets, recipes
from app.api.conversations import router as conversations_router
from app.api.invitations import router as invitations_router
from app.api.websocket import websocket_endpoint

# Import all models so SQLAlchemy metadata is populated before create_all
from app.models import database_models  # noqa: F401 — side-effect import
from app.models import workspace_models  # noqa: F401 — side-effect import

logger = logging.getLogger(__name__)

_tess = ensure_tesseract_on_path()
if _tess:
    _td = os.environ.get("TESSDATA_PREFIX")
    logger.info(
        "Tesseract available for PDF OCR: %s (TESSDATA_PREFIX=%s)",
        _tess,
        _td or "(unset — eng.traineddata must be on default search path)",
    )
else:
    logger.warning(
        "Tesseract not found — scanned PDFs will stay empty unless you install it "
        "(brew install tesseract) or use an OCR Endpoint URL on the Data Processing tile."
    )

# ---------------------------------------------------------------------------
# Database table initialisation
# ---------------------------------------------------------------------------
# In local SQLite demo mode we rebuild schema from models to avoid drift from
# older DB files (missing columns/tables causing noisy 500s in the UI).
# In Supabase mode we keep the non-destructive create_all behavior.
try:
    if settings.SUPABASE_DB_URL.startswith("sqlite"):
        logger.warning("SQLite demo mode detected — rebuilding local schema from ORM models.")
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        # SupabaseBase models use Postgres-specific types/defaults (UUID/JSONB/
        # gen_random_uuid). Do not apply them against SQLite.
        logger.info("SQLite schema rebuilt successfully.")
    else:
        # Creates Agent, Tool, Recipe (recipe_configs), RecipeRun (recipe_run_jobs)
        # tables via SUPABASE_DB_URL on first startup.
        # Workspace-scoped tables (uuid-pk recipes, datasets, conversations…)
        # are managed exclusively via SQL migrations in backend/sql/.
        Base.metadata.create_all(bind=engine)
        logger.info("Database tables verified / created successfully.")
except Exception as _db_init_err:
    logger.error(
        "Could not initialise database tables: %s\n"
        "  ► Check that SUPABASE_DB_URL in backend/.env contains your actual\n"
        "    Supabase database password (replace YOUR_PASSWORD).\n"
        "  ► The server will still start but DB-dependent routes will fail.",
        _db_init_err,
    )

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Agentic AI Platform — No-code agent builder",
)

# CORS — regex covers any localhost port so the dev server port shift never breaks things.
# In production, replace allow_origin_regex with your actual domain in allow_origins.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[],                                        # explicit list (empty — regex handles dev)
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------
app.include_router(agents.router,        prefix=settings.API_V1_PREFIX)
app.include_router(tools.router,         prefix=settings.API_V1_PREFIX)
app.include_router(chat.router,          prefix=settings.API_V1_PREFIX)
app.include_router(models.router,        prefix=settings.API_V1_PREFIX)
app.include_router(assets.router,        prefix=settings.API_V1_PREFIX)
app.include_router(recipes.router,       prefix=settings.API_V1_PREFIX)
app.include_router(conversations_router, prefix=settings.API_V1_PREFIX)
app.include_router(invitations_router,  prefix=settings.API_V1_PREFIX)


# ---------------------------------------------------------------------------
# WebSocket chat endpoint
# ---------------------------------------------------------------------------
@app.websocket("/ws/chat")
async def websocket_chat(websocket: WebSocket):
    """WebSocket endpoint for streaming chat."""
    db = next(get_db())
    try:
        await websocket_endpoint(websocket, db)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Health / root
# ---------------------------------------------------------------------------
@app.get("/")
async def root():
    return {
        "message": "Agentic AI Platform API",
        "version": settings.VERSION,
        "docs": "/docs",
        "supabase_connected": is_supabase_ready(),
    }


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "supabase_connected": is_supabase_ready(),
    }
