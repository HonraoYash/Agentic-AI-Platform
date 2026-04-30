"""Conversations API — Supabase-backed, replaces frontend localStorage."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.supabase_db import get_supabase_db
from app.services.conversation_service import ConversationService

router = APIRouter(prefix="/conversations", tags=["conversations"])


# ---------------------------------------------------------------------------
# Request / response schemas (inline — simple enough not to need a separate file)
# ---------------------------------------------------------------------------

class ConversationCreate(BaseModel):
    agent_id: int
    agent_name: str
    title: str | None = None


class MessageCreate(BaseModel):
    role: str   # user | assistant | system
    content: str
    trace: list[dict[str, Any]] | None = None  # assistant-only: legacy inline trace
    langsmith_run_id: str | None = None  # assistant-only: LangSmith root run id


class ConversationResponse(BaseModel):
    id: str
    agentId: int | None
    agentName: str
    title: str | None
    messages: list[dict[str, Any]]
    createdAt: str | None
    updatedAt: str | None

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.post("/", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    payload: ConversationCreate,
    db: Session = Depends(get_supabase_db),
):
    """Create a new conversation in Supabase."""
    conv = ConversationService.create(
        db,
        agent_id=payload.agent_id,
        agent_name=payload.agent_name,
        title=payload.title,
    )
    return ConversationService.conversation_to_dict(conv, [])


@router.get("/", response_model=list[ConversationResponse])
async def list_conversations(db: Session = Depends(get_supabase_db)):
    """List all conversations (most recent first)."""
    convs = ConversationService.list_for_workspace(db)
    result = []
    for conv in convs:
        msgs = ConversationService.get_messages(db, conv.id)
        result.append(ConversationService.conversation_to_dict(conv, msgs))
    return result


@router.get("/{conversation_id}", response_model=ConversationResponse)
async def get_conversation(conversation_id: str, db: Session = Depends(get_supabase_db)):
    """Get a single conversation with all messages."""
    try:
        cid = uuid.UUID(conversation_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid conversation ID.")
    conv = ConversationService.get(db, cid)
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    msgs = ConversationService.get_messages(db, cid)
    return ConversationService.conversation_to_dict(conv, msgs)


@router.post("/{conversation_id}/messages", status_code=status.HTTP_201_CREATED)
async def add_message(
    conversation_id: str,
    payload: MessageCreate,
    db: Session = Depends(get_supabase_db),
):
    """Append a message to a conversation."""
    try:
        cid = uuid.UUID(conversation_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid conversation ID.")
    conv = ConversationService.get(db, cid)
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    msg = ConversationService.add_message(
        db,
        cid,
        role=payload.role,
        content=payload.content,
        trace=payload.trace,
        langsmith_run_id=payload.langsmith_run_id,
    )
    return {
        "id": str(msg.id),
        "role": msg.role,
        "content": msg.content,
        "timestamp": msg.created_at.isoformat() if msg.created_at else None,
        "trace": msg.trace_json,
        "langsmith_run_id": msg.langsmith_run_id,
    }


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: str, db: Session = Depends(get_supabase_db)):
    """Delete a conversation and all its messages."""
    try:
        cid = uuid.UUID(conversation_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid conversation ID.")
    deleted = ConversationService.delete(db, cid)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")


@router.delete("/{conversation_id}/messages/{message_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_message(
    conversation_id: str,
    message_id: str,
    db: Session = Depends(get_supabase_db),
):
    """Delete a single message from a conversation."""
    try:
        mid = uuid.UUID(message_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid message ID.")
    deleted = ConversationService.delete_message(db, mid)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found.")
