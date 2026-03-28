"""SQLAlchemy database models — Supabase PostgreSQL backend.

All tables live in the Supabase PostgreSQL database (DATABASE_URL points to
Supabase).  Recipe / RecipeRun are defined exclusively in workspace_models.py
(UUID PK, full workspace schema) — they are NOT here to avoid table conflicts.

Agent and Tool keep bigserial integer PKs so existing API routes and the
frontend continue to work without any changes.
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
    agent_id       = Column(Integer, ForeignKey("agents.id"), nullable=True)
    created_at     = Column(DateTime(timezone=True), server_default=func.now())
    updated_at     = Column(DateTime(timezone=True), onupdate=func.now())

    agent = relationship("Agent", back_populates="tools")
