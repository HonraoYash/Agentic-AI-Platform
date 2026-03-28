"""FastAPI application entry point."""
import logging
from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.database import engine, Base, get_db
from app.core.supabase_db import supabase_engine, SupabaseBase, is_supabase_ready
from app.api import agents, tools, chat, models, assets, recipes
from app.api.conversations import router as conversations_router
from app.api.websocket import websocket_endpoint

# Import all models so SQLAlchemy metadata is populated before create_all
from app.models import database_models  # noqa: F401 — side-effect import
from app.models import workspace_models  # noqa: F401 — side-effect import

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Database table initialisation
# ---------------------------------------------------------------------------
# Agents + Tools live in the main engine (DATABASE_URL → Supabase).
# All workspace-scoped tables (recipes, recipe_runs, datasets, conversations…)
# were created via sql/supabase_full_schema.sql — we do NOT call create_all
# for SupabaseBase to avoid conflicting with the carefully designed SQL schema.
Base.metadata.create_all(bind=engine)

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Agentic AI Platform — No-code agent builder",
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
    ],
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
