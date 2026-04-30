"""SQLAlchemy database models — Supabase PostgreSQL backend.

Agent and Tool keep bigserial integer PKs so existing API routes and the
frontend continue to work without any changes.

Recipe and RecipeRun use integer PKs and map to 'recipe_configs' /
'recipe_run_jobs' tables (distinct from the workspace-schema UUID-PK tables
'recipes' / 'recipe_runs' managed by workspace_models.py).
"""
from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime, ForeignKey, JSON, BigInteger
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.database import Base


class Agent(Base):
    """AI agent configuration."""
    __tablename__ = "agents"

    id            = Column(Integer, primary_key=True, index=True)
    workspace_id  = Column(UUID(as_uuid=True), nullable=True)   # FK resolved at Supabase level
    name          = Column(String(100), unique=True, nullable=False, index=True)
    description   = Column(Text, nullable=True)
    system_prompt = Column(Text, nullable=False)
    model         = Column(String(100), default="llama3.2")
    temperature   = Column(String(10), default="0.7")
    is_active     = Column(Boolean, default=True)
    created_at    = Column(DateTime(timezone=True), server_default=func.now())
    updated_at    = Column(DateTime(timezone=True), onupdate=func.now())

    tools = relationship("Tool", back_populates="agent", cascade="all, delete-orphan")


class Tool(Base):
    """Tool configuration attached to an agent."""
    __tablename__ = "tools"

    id             = Column(Integer, primary_key=True, index=True)
    workspace_id   = Column(UUID(as_uuid=True), nullable=True)
    name           = Column(String(100), unique=True, nullable=False, index=True)
    description    = Column(Text, nullable=False)
    tool_type      = Column(String(50), nullable=False)   # builtin | custom
    implementation = Column(Text, nullable=True)
    parameters     = Column(JSON, nullable=True)
    capabilities   = Column(JSON, nullable=True)
    agent_id       = Column(Integer, ForeignKey("agents.id"), nullable=True)
    created_at     = Column(DateTime(timezone=True), server_default=func.now())
    updated_at     = Column(DateTime(timezone=True), onupdate=func.now())

    agent = relationship("Agent", back_populates="tools")


class Recipe(Base):
    """Recipe (pipeline blueprint) — integer PK, maps to 'recipe_configs' table."""
    __tablename__ = "recipe_configs"

    id                  = Column(Integer, primary_key=True, index=True)
    name                = Column(String(150), nullable=False, index=True)
    description         = Column(Text, nullable=True)
    recipe_type         = Column(String(100), nullable=False, index=True, default="knowledge_base")
    use_default_template = Column(Boolean, default=False)
    nodes               = Column(JSON, nullable=False, default=list)
    edges               = Column(JSON, nullable=False, default=list)
    settings            = Column(JSON, nullable=True)
    created_at          = Column(DateTime(timezone=True), server_default=func.now())
    updated_at          = Column(DateTime(timezone=True), onupdate=func.now())

    runs = relationship("RecipeRun", back_populates="recipe", cascade="all, delete-orphan")


class RecipeRun(Base):
    """Recipe execution run — maps to 'recipe_run_jobs' table."""
    __tablename__ = "recipe_run_jobs"

    id           = Column(Integer, primary_key=True, index=True)
    recipe_id    = Column(Integer, ForeignKey("recipe_configs.id"), nullable=False, index=True)
    run_id       = Column(String(64), nullable=False, index=True)
    status       = Column(String(40), nullable=False, default="created")
    stage_logs   = Column(JSON, nullable=False, default=list)
    run_metadata = Column(JSON, nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())
    updated_at   = Column(DateTime(timezone=True), onupdate=func.now())

    recipe = relationship("Recipe", back_populates="runs")
