"""SQLAlchemy models for the workspace-scoped Supabase schema.

These 7 models map 1-to-1 to the tables defined in
``backend/sql/supabase_full_schema.sql``.  They use ``SupabaseBase`` (a
separate DeclarativeBase) and the Supabase PostgreSQL engine from
``app.core.supabase_db`` — completely independent from the legacy SQLite
models in ``database_models.py``.

Python class names are prefixed/suffixed to avoid import-time confusion when
both model files are loaded in the same process (the underlying SQL table names
are still ``workspaces``, ``recipes``, etc. — matching the schema file exactly).

Table dependency order (mirrors FK dependency):
    1. Workspace
    2. WorkspaceSecret
    3. WsRecipe
    4. WsRecipeRun
    5. WsDataset
    6. WsDatasetItem
    7. WsRecipeRunLog
"""
from __future__ import annotations

import uuid
from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.supabase_db import SupabaseBase

# ---------------------------------------------------------------------------
# Stable default workspace UUID.  Must match the seed in the SQL file.
# Code can use this constant instead of hitting the DB.
# ---------------------------------------------------------------------------
DEFAULT_WORKSPACE_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


# ---------------------------------------------------------------------------
# Table 1: workspaces
# ---------------------------------------------------------------------------
class Workspace(SupabaseBase):
    """Top-level tenant.  One per team/user (auth-ready via workspace_id FKs)."""

    __tablename__ = "workspaces"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    name        = Column(Text, nullable=False)
    created_at  = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at  = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    secrets      = relationship("WorkspaceSecret", back_populates="workspace", cascade="all, delete-orphan")
    recipes      = relationship("WsRecipe",         back_populates="workspace")
    recipe_runs  = relationship("WsRecipeRun",      back_populates="workspace")
    datasets     = relationship("WsDataset",        back_populates="workspace")
    dataset_items = relationship("WsDatasetItem",   back_populates="workspace")

    def __repr__(self) -> str:
        return f"<Workspace id={self.id} name={self.name!r}>"


# ---------------------------------------------------------------------------
# Table 2: workspace_secrets
# ---------------------------------------------------------------------------
class WorkspaceSecret(SupabaseBase):
    """Per-workspace secret store.  Tile configs reference key_name only."""

    __tablename__ = "workspace_secrets"
    __table_args__ = (
        UniqueConstraint("workspace_id", "key_name", name="uq_workspace_secrets_name"),
    )

    id           = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    key_name     = Column(Text, nullable=False)   # e.g. "qdrant_endpoint"
    key_value    = Column(Text, nullable=False)   # plaintext now; Vault later
    created_at   = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at   = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    workspace = relationship("Workspace", back_populates="secrets")

    def __repr__(self) -> str:
        return f"<WorkspaceSecret workspace={self.workspace_id} key={self.key_name!r}>"


# ---------------------------------------------------------------------------
# Table 3: recipes (workspace-scoped)
# ---------------------------------------------------------------------------
class WsRecipe(SupabaseBase):
    """Pipeline blueprint — not a run, just the saved DAG definition."""

    __tablename__ = "recipes"

    id           = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True)
    name         = Column(Text, nullable=False)
    description  = Column(Text, nullable=True)
    recipe_type  = Column(Text, nullable=False, default="knowledge_base")
    dag_json     = Column(
        JSONB,
        nullable=False,
        server_default=text('\'{"nodes":[],"edges":[]}\'::jsonb'),
    )
    created_at   = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at   = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    workspace = relationship("Workspace", back_populates="recipes")
    runs      = relationship("WsRecipeRun", back_populates="recipe", cascade="all, delete-orphan")
    datasets  = relationship("WsDataset",   back_populates="recipe")

    def __repr__(self) -> str:
        return f"<WsRecipe id={self.id} name={self.name!r} type={self.recipe_type!r}>"


# ---------------------------------------------------------------------------
# Table 4: recipe_runs
# ---------------------------------------------------------------------------
class WsRecipeRun(SupabaseBase):
    """One row per pipeline execution.  Tracks overall status."""

    __tablename__ = "recipe_runs"

    id            = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    recipe_id     = Column(UUID(as_uuid=True), ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False)
    workspace_id  = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True)
    status        = Column(Text, nullable=False, default="pending")    # pending|running|completed|failed
    triggered_by  = Column(Text, nullable=False, default="manual")     # manual|api|schedule
    started_at    = Column(DateTime(timezone=True), nullable=True)
    completed_at  = Column(DateTime(timezone=True), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at    = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    workspace = relationship("Workspace",  back_populates="recipe_runs")
    recipe    = relationship("WsRecipe",   back_populates="runs")
    datasets  = relationship("WsDataset",  back_populates="run")
    logs      = relationship("WsRecipeRunLog", back_populates="run", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<WsRecipeRun id={self.id} status={self.status!r}>"


# ---------------------------------------------------------------------------
# Table 5: datasets
# ---------------------------------------------------------------------------
class WsDataset(SupabaseBase):
    """Persistent artifact produced by a recipe run.  Lives beyond the run."""

    __tablename__ = "datasets"

    # 24-char hex (secrets.token_hex(12)) — MongoDB-style ID.
    id           = Column(Text, primary_key=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True)
    recipe_id    = Column(UUID(as_uuid=True), ForeignKey("recipes.id", ondelete="SET NULL"), nullable=True)
    run_id       = Column(UUID(as_uuid=True), ForeignKey("recipe_runs.id", ondelete="SET NULL"), nullable=True)
    name         = Column(Text, nullable=False)
    description  = Column(Text, nullable=True)
    source_config = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    doc_count    = Column(Integer, nullable=False, default=0)
    status       = Column(Text, nullable=False, default="building")   # building|ready|failed
    created_at   = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at   = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    workspace = relationship("Workspace",   back_populates="datasets")
    recipe    = relationship("WsRecipe",    back_populates="datasets")
    run       = relationship("WsRecipeRun", back_populates="datasets")
    items     = relationship("WsDatasetItem", back_populates="dataset", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<WsDataset id={self.id!r} name={self.name!r} status={self.status!r}>"


# ---------------------------------------------------------------------------
# Table 6: dataset_items
# ---------------------------------------------------------------------------
class WsDatasetItem(SupabaseBase):
    """One row per document.  Full per-document audit trail across all stages."""

    __tablename__ = "dataset_items"

    # 24-char hex
    id           = Column(Text, primary_key=True)
    dataset_id   = Column(Text, ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True)

    # Source file
    source_url      = Column(Text, nullable=True)
    file_name       = Column(Text, nullable=True)
    file_type       = Column(Text, nullable=True)     # pdf | docx | xlsx | gsheet | csv
    file_size_bytes = Column(BigInteger, nullable=True)

    # OCR / text extraction stage
    ocr_status       = Column(Text, nullable=False, default="pending")   # pending|processing|completed|failed|skipped
    ocr_text         = Column(Text, nullable=True)                        # can be very large
    ocr_provider     = Column(Text, nullable=True)                        # pymupdf | custom_endpoint
    ocr_completed_at = Column(DateTime(timezone=True), nullable=True)

    # Metadata extraction stage
    metadata_status       = Column(Text, nullable=False, default="pending")
    metadata_json         = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    metadata_model        = Column(Text, nullable=True)
    metadata_completed_at = Column(DateTime(timezone=True), nullable=True)

    # Embedding stage
    embedding_status       = Column(Text, nullable=False, default="pending")
    embedding_model        = Column(Text, nullable=True)
    chunk_count            = Column(Integer, nullable=True)
    embedding_completed_at = Column(DateTime(timezone=True), nullable=True)

    # Qdrant reference
    qdrant_collection = Column(Text, nullable=True)
    qdrant_point_ids  = Column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    dataset   = relationship("WsDataset",   back_populates="items")
    workspace = relationship("Workspace",   back_populates="dataset_items")
    logs      = relationship("WsRecipeRunLog", back_populates="dataset_item")

    def __repr__(self) -> str:
        return (
            f"<WsDatasetItem id={self.id!r} file={self.file_name!r} "
            f"ocr={self.ocr_status!r} emb={self.embedding_status!r}>"
        )


# ---------------------------------------------------------------------------
# Table 7: recipe_run_logs
# ---------------------------------------------------------------------------
class WsRecipeRunLog(SupabaseBase):
    """Fine-grained event log.  One row per event — structured stdout."""

    __tablename__ = "recipe_run_logs"

    id              = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    run_id          = Column(UUID(as_uuid=True), ForeignKey("recipe_runs.id", ondelete="CASCADE"), nullable=False)
    dataset_item_id = Column(Text, ForeignKey("dataset_items.id", ondelete="SET NULL"), nullable=True)
    node_id         = Column(Text, nullable=True)    # canvas tile ID
    node_type       = Column(Text, nullable=True)    # data_source | dataset | data_processing | knowledge_base
    level           = Column(Text, nullable=False, default="info")   # info | warning | error
    message         = Column(Text, nullable=False)
    extra_metadata  = Column("metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at      = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    run         = relationship("WsRecipeRun",    back_populates="logs")
    dataset_item = relationship("WsDatasetItem", back_populates="logs")

    def __repr__(self) -> str:
        return f"<WsRecipeRunLog run={self.run_id} level={self.level!r} node={self.node_type!r}>"


# ---------------------------------------------------------------------------
# Table 10: conversations  (UUID PK)
# ---------------------------------------------------------------------------
class WsConversation(SupabaseBase):
    """Chat session — one row per conversation thread."""

    __tablename__ = "conversations"

    id           = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True)
    agent_id     = Column(BigInteger, nullable=True)   # references agents.id (no FK model-level; done at SQL level)
    agent_name   = Column(Text, nullable=False, default="")
    title        = Column(Text, nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at   = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    workspace = relationship("Workspace", foreign_keys=[workspace_id])
    messages  = relationship("WsMessage", back_populates="conversation", cascade="all, delete-orphan",
                             order_by="WsMessage.created_at")

    def __repr__(self) -> str:
        return f"<WsConversation id={self.id} agent_id={self.agent_id} title={self.title!r}>"


# ---------------------------------------------------------------------------
# Table 11: messages  (UUID PK)
# ---------------------------------------------------------------------------
class WsMessage(SupabaseBase):
    """Individual chat message within a conversation."""

    __tablename__ = "messages"

    id              = Column(UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    conversation_id = Column(UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False)
    workspace_id    = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True)
    role            = Column(Text, nullable=False)    # user | assistant | system
    content         = Column(Text, nullable=False)
    trace_json          = Column(JSONB, nullable=True)    # per-assistant-message execution trace (JSON array)
    langsmith_run_id    = Column(String(64), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    conversation = relationship("WsConversation", back_populates="messages")

    def __repr__(self) -> str:
        return f"<WsMessage id={self.id} role={self.role!r} conv={self.conversation_id}>"
