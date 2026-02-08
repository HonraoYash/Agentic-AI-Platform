"""API endpoints for tool management."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List, Any
from app.core.database import get_db
from app.schemas.pydantic_models import (
    ToolCreate,
    ToolUpdate,
    ToolResponse,
    ToolInvokeRequest,
    AvailableBuiltinTool,
    CreateBuiltinToolRequest,
)
from app.services.tool_service import ToolService
from app.services.tool_executor import ToolExecutor
from tools.builtin.registry import list_available_builtin_tools

router = APIRouter(prefix="/tools", tags=["tools"])


@router.post("/", response_model=ToolResponse, status_code=status.HTTP_201_CREATED)
async def create_tool(tool: ToolCreate, db: Session = Depends(get_db)):
    """Create a new tool."""
    # Check if tool with same name exists
    existing = ToolService.get_tool_by_name(db, tool.name)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Tool with name '{tool.name}' already exists"
        )
    
    return ToolService.create_tool(db, tool)


@router.get("/", response_model=List[ToolResponse])
async def get_tools(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    """Get all tools."""
    return ToolService.get_all_tools(db, skip=skip, limit=limit)


@router.get("/builtin", response_model=List[ToolResponse])
async def get_builtin_tools(db: Session = Depends(get_db)):
    """Get all builtin tools (stored in DB)."""
    return ToolService.get_builtin_tools(db)


@router.get("/available-builtin", response_model=List[AvailableBuiltinTool])
async def get_available_builtin_tools():
    """Get list of available built-in tools that can be created (Google Trends, etc.)."""
    return [AvailableBuiltinTool(**t) for t in list_available_builtin_tools()]


@router.post("/create-builtin", response_model=ToolResponse, status_code=status.HTTP_201_CREATED)
async def create_builtin_tool(req: CreateBuiltinToolRequest, db: Session = Depends(get_db)):
    """Create a built-in tool from a template (e.g., Google Trends)."""
    available = {t["name"]: t for t in list_available_builtin_tools()}
    if req.builtin_name not in available:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown built-in tool: '{req.builtin_name}'. Available: {list(available.keys())}",
        )
    template = available[req.builtin_name]
    tool_name = (req.name or req.builtin_name).strip() or req.builtin_name
    tool = ToolCreate(
        name=tool_name,
        description=template["description"],
        tool_type="builtin",
        implementation=req.builtin_name,  # Store builtin type for execution lookup
        parameters=template.get("parameters"),
        agent_id=req.agent_id,
    )
    existing = ToolService.get_tool_by_name(db, tool.name)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Tool with name '{tool.name}' already exists",
        )
    return ToolService.create_tool(db, tool)


@router.post("/{tool_id}/invoke")
async def invoke_tool(tool_id: int, req: ToolInvokeRequest | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Execute a tool and return the JSON result. Used when an agent invokes the tool."""
    tool = ToolService.get_tool(db, tool_id)
    if not tool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tool with ID {tool_id} not found",
        )
    params = (req.parameters if req else None) or {}
    return ToolExecutor.execute(tool, params)


@router.get("/agent/{agent_id}", response_model=List[ToolResponse])
async def get_tools_by_agent(agent_id: int, db: Session = Depends(get_db)):
    """Get all tools for a specific agent."""
    return ToolService.get_tools_by_agent(db, agent_id)


@router.get("/{tool_id}", response_model=ToolResponse)
async def get_tool(tool_id: int, db: Session = Depends(get_db)):
    """Get tool by ID."""
    tool = ToolService.get_tool(db, tool_id)
    if not tool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tool with ID {tool_id} not found"
        )
    return tool


@router.put("/{tool_id}", response_model=ToolResponse)
async def update_tool(
    tool_id: int,
    tool_update: ToolUpdate,
    db: Session = Depends(get_db)
):
    """Update a tool."""
    tool = ToolService.update_tool(db, tool_id, tool_update)
    if not tool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tool with ID {tool_id} not found"
        )
    return tool


@router.delete("/{tool_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tool(tool_id: int, db: Session = Depends(get_db)):
    """Delete a tool."""
    success = ToolService.delete_tool(db, tool_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tool with ID {tool_id} not found"
        )




