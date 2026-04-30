"""API endpoints for agent management."""
import asyncio
import os
import uuid
from datetime import datetime, timezone
from typing import Any, List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.supabase_db import get_supabase_db
from app.models.workspace_models import WsConversation, WsMessage
from app.schemas.pydantic_models import AgentCreate, AgentUpdate, AgentResponse
from app.services.agent_service import AgentService


def _resolve_langsmith_run_for_trace(ls: Any, rid: str, proj: str) -> Any | None:
    """Return the LangSmith run for `read_run` / trace display, or None if not yet visible."""
    from langsmith import utils as ls_utils

    try:
        return ls.read_run(rid)
    except ls_utils.LangSmithNotFoundError:
        pass
    if proj:
        roots = list(ls.list_runs(project_name=proj, trace_id=rid, is_root=True, limit=5))
        if roots:
            return roots[0]
        in_trace = list(ls.list_runs(project_name=proj, trace_id=rid, limit=30))
        for cand in in_trace:
            if getattr(cand, "parent_run_id", None) in (None, ""):
                return cand
        if in_trace:
            return sorted(in_trace, key=lambda r: (getattr(r, "dotted_order", "") or ""))[0]
    try:
        roots = list(ls.list_runs(trace_id=rid, is_root=True, limit=5))
        if roots:
            return roots[0]
    except Exception:
        pass
    return None


router = APIRouter(prefix="/agents", tags=["agents"])


@router.post("/", response_model=AgentResponse, status_code=status.HTTP_201_CREATED)
async def create_agent(agent: AgentCreate, db: Session = Depends(get_db)):
    """Create a new agent."""
    # Check if agent with same name exists
    existing = AgentService.get_agent_by_name(db, agent.name)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Agent with name '{agent.name}' already exists"
        )
    
    return AgentService.create_agent(db, agent)


@router.get("/", response_model=List[AgentResponse])
async def get_agents(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    """Get all agents."""
    return AgentService.get_all_agents(db, skip=skip, limit=limit)


@router.get("/active", response_model=List[AgentResponse])
async def get_active_agents(db: Session = Depends(get_db)):
    """Get all active agents."""
    return AgentService.get_active_agents(db)


@router.get("/{agent_id}/messages/{message_id}/trace")
async def get_message_langsmith_trace(
    agent_id: int,
    message_id: str,
    db: Session = Depends(get_supabase_db),
) -> dict[str, Any]:
    """Fetch LangSmith run tree for an assistant message (requires LANGCHAIN_API_KEY)."""
    try:
        mid = uuid.UUID(message_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid message ID.")
    msg = db.get(WsMessage, mid)
    if not msg or msg.role != "assistant" or not msg.langsmith_run_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trace not found.")
    conv = db.get(WsConversation, msg.conversation_id)
    if not conv or conv.agent_id != agent_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trace not found.")
    try:
        from langsmith import Client as LangSmithClient
        from langsmith import utils as ls_utils
    except ImportError as e:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"LangSmith client not installed: {e}",
        ) from e
    ls = LangSmithClient()
    rid = msg.langsmith_run_id.strip()
    proj = (settings.LANGCHAIN_PROJECT or os.environ.get("LANGCHAIN_PROJECT") or "").strip()
    run: Any | None = None
    try:
        for attempt in range(5):
            run = _resolve_langsmith_run_for_trace(ls, rid, proj)
            if run is not None:
                break
            if attempt < 4:
                await asyncio.sleep(0.5)
        if run is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    "LangSmith has no run for this id. Ensure LANGCHAIN_TRACING_V2 is on, "
                    "LANGCHAIN_PROJECT matches the project in the LangSmith UI, and wait a few "
                    "seconds for the trace to sync."
                ),
            )
    except HTTPException:
        raise
    except ls_utils.LangSmithAuthError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"LangSmith authentication failed. Check LANGCHAIN_API_KEY in backend/.env: {e}",
        ) from e

    child_runs: list[Any] = []
    try:
        child_runs = list(ls.list_runs(parent_run_id=run.id))
    except Exception:
        try:
            child_runs = list(ls.list_runs(filter=f'eq(parent_run_id, "{run.id}")'))
        except Exception:
            child_runs = []

    def _ts(x: Any) -> datetime:
        t = getattr(x, "start_time", None) or getattr(x, "end_time", None)
        if t is not None:
            return t
        return datetime.min.replace(tzinfo=timezone.utc)

    child_runs = sorted(child_runs, key=_ts)
    total_ms: int | None = None
    st, et = getattr(run, "start_time", None), getattr(run, "end_time", None)
    if st and et:
        total_ms = int((et - st).total_seconds() * 1000)
    steps: list[dict[str, Any]] = []
    for r in child_runs:
        rs, re_ = getattr(r, "start_time", None), getattr(r, "end_time", None)
        lm: int | None = None
        if rs and re_:
            lm = int((re_ - rs).total_seconds() * 1000)
        steps.append(
            {
                "node": getattr(r, "name", None) or getattr(r, "run_type", None) or "run",
                "start_time": rs.isoformat() if rs else None,
                "latency_ms": lm,
                "input": getattr(r, "inputs", None),
                "output": getattr(r, "outputs", None),
                "error": getattr(r, "error", None),
            }
        )
    langsmith_url = getattr(run, "url", None)
    if not langsmith_url and getattr(run, "id", None):
        langsmith_url = f"https://smith.langchain.com/public/{run.id}/r"
    return {
        "run_id": str(run.id),
        "status": getattr(run, "status", None),
        "total_tokens": getattr(run, "total_tokens", None),
        "total_cost": getattr(run, "total_cost", None),
        "latency_ms": total_ms,
        "steps": steps,
        "langsmith_url": langsmith_url,
    }


@router.get("/{agent_id}", response_model=AgentResponse)
async def get_agent(agent_id: int, db: Session = Depends(get_db)):
    """Get agent by ID."""
    agent = AgentService.get_agent(db, agent_id)
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent with ID {agent_id} not found"
        )
    return agent


@router.put("/{agent_id}", response_model=AgentResponse)
async def update_agent(
    agent_id: int,
    agent_update: AgentUpdate,
    db: Session = Depends(get_db)
):
    """Update an agent."""
    agent = AgentService.update_agent(db, agent_id, agent_update)
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent with ID {agent_id} not found"
        )
    return agent


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(agent_id: int, db: Session = Depends(get_db)):
    """Delete an agent."""
    success = AgentService.delete_agent(db, agent_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent with ID {agent_id} not found"
        )




