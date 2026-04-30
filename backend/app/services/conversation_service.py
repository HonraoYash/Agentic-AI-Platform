"""Supabase-backed conversation and message service.

Replaces the frontend localStorage store.  All conversation state now lives
in Supabase PostgreSQL — persistent, queryable, and workspace-aware from day 1.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.workspace_models import (
    DEFAULT_WORKSPACE_ID,
    WsConversation,
    WsMessage,
)


def _utc() -> datetime:
    return datetime.now(timezone.utc)


class ConversationService:
    """CRUD for conversations and messages."""

    # ------------------------------------------------------------------
    # Conversations
    # ------------------------------------------------------------------

    @staticmethod
    def create(
        db: Session,
        agent_id: int,
        agent_name: str,
        title: str | None = None,
        workspace_id: uuid.UUID = DEFAULT_WORKSPACE_ID,
    ) -> WsConversation:
        conv = WsConversation(
            workspace_id=workspace_id,
            agent_id=agent_id,
            agent_name=agent_name,
            title=title or f"Chat with {agent_name}",
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)
        return conv

    @staticmethod
    def get(db: Session, conversation_id: uuid.UUID) -> WsConversation | None:
        return db.get(WsConversation, conversation_id)

    @staticmethod
    def list_for_workspace(
        db: Session,
        workspace_id: uuid.UUID = DEFAULT_WORKSPACE_ID,
        limit: int = 200,
    ) -> list[WsConversation]:
        return (
            db.query(WsConversation)
            .filter(WsConversation.workspace_id == workspace_id)
            .order_by(WsConversation.updated_at.desc())
            .limit(limit)
            .all()
        )

    @staticmethod
    def touch(db: Session, conv: WsConversation) -> WsConversation:
        """Bump updated_at so the conversation surfaces at the top of the list."""
        conv.updated_at = _utc()
        db.commit()
        db.refresh(conv)
        return conv

    @staticmethod
    def update_title(db: Session, conv: WsConversation, title: str) -> WsConversation:
        conv.title = title
        conv.updated_at = _utc()
        db.commit()
        db.refresh(conv)
        return conv

    @staticmethod
    def delete(db: Session, conversation_id: uuid.UUID) -> bool:
        conv = db.get(WsConversation, conversation_id)
        if not conv:
            return False
        db.delete(conv)
        db.commit()
        return True

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------

    @staticmethod
    def add_message(
        db: Session,
        conversation_id: uuid.UUID,
        role: str,
        content: str,
        workspace_id: uuid.UUID = DEFAULT_WORKSPACE_ID,
        trace: list[dict[str, Any]] | None = None,
        langsmith_run_id: str | None = None,
    ) -> WsMessage:
        msg = WsMessage(
            conversation_id=conversation_id,
            workspace_id=workspace_id,
            role=role,
            content=content,
            trace_json=trace,
            langsmith_run_id=langsmith_run_id,
        )
        db.add(msg)
        # bump conversation updated_at in same transaction
        conv = db.get(WsConversation, conversation_id)
        if conv:
            conv.updated_at = _utc()
        db.commit()
        db.refresh(msg)
        return msg

    @staticmethod
    def get_messages(
        db: Session,
        conversation_id: uuid.UUID,
        limit: int = 1000,
    ) -> list[WsMessage]:
        return (
            db.query(WsMessage)
            .filter(WsMessage.conversation_id == conversation_id)
            .order_by(WsMessage.created_at)
            .limit(limit)
            .all()
        )

    @staticmethod
    def delete_message(db: Session, message_id: uuid.UUID) -> bool:
        msg = db.get(WsMessage, message_id)
        if not msg:
            return False
        db.delete(msg)
        db.commit()
        return True

    @staticmethod
    def conversation_to_dict(conv: WsConversation, messages: list[WsMessage]) -> dict[str, Any]:
        """Serialize a conversation + messages to the frontend Conversation shape."""
        return {
            "id": str(conv.id),
            "agentId": conv.agent_id,
            "agentName": conv.agent_name,
            "title": conv.title,
            "messages": [
                {
                    "id": str(m.id),
                    "role": m.role,
                    "content": m.content,
                    "timestamp": m.created_at.isoformat() if m.created_at else None,
                    "trace": m.trace_json,
                    "langsmith_run_id": m.langsmith_run_id,
                }
                for m in messages
            ],
            "createdAt": conv.created_at.isoformat() if conv.created_at else None,
            "updatedAt": conv.updated_at.isoformat() if conv.updated_at else None,
        }
