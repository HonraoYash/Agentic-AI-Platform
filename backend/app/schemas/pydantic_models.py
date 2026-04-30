"""Pydantic schemas for request/response validation."""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime


# Agent Schemas
class AgentBase(BaseModel):
    """Base agent schema."""
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = None
    system_prompt: str = Field(..., min_length=1)
    model: str = "llama3.2"
    temperature: str = "0.7"
    is_active: bool = True


class AgentCreate(AgentBase):
    """Schema for creating an agent."""
    pass


class AgentUpdate(BaseModel):
    """Schema for updating an agent."""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    description: Optional[str] = None
    system_prompt: Optional[str] = Field(None, min_length=1)
    model: Optional[str] = None
    temperature: Optional[str] = None
    is_active: Optional[bool] = None


class AgentResponse(AgentBase):
    """Schema for agent response."""
    id: int
    created_at: datetime
    updated_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True


# Tool Schemas
class ToolBase(BaseModel):
    """Base tool schema."""
    name: str = Field(..., min_length=1, max_length=100)
    description: str = Field(..., min_length=1)
    tool_type: str = Field(..., pattern="^(builtin|custom)$")
    implementation: Optional[str] = None
    parameters: Optional[Dict[str, Any]] = None
    capabilities: Optional[Dict[str, Any]] = None


class ToolCreate(ToolBase):
    """Schema for creating a tool."""
    agent_id: Optional[int] = None


class ToolUpdate(BaseModel):
    """Schema for updating a tool."""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    description: Optional[str] = Field(None, min_length=1)
    tool_type: Optional[str] = Field(None, pattern="^(builtin|custom)$")
    implementation: Optional[str] = None
    parameters: Optional[Dict[str, Any]] = None
    capabilities: Optional[Dict[str, Any]] = None
    agent_id: Optional[int] = None


class ToolResponse(ToolBase):
    """Schema for tool response."""
    id: int
    agent_id: Optional[int] = None
    created_at: datetime
    updated_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True


class ToolInvokeRequest(BaseModel):
    """Schema for tool invocation request."""
    parameters: Optional[Dict[str, Any]] = None  # e.g., {"geo": "US"} for Google Trends


class AvailableBuiltinTool(BaseModel):
    """Schema for available built-in tool template."""
    name: str
    description: str
    parameters: Optional[Dict[str, Any]] = None


class CreateBuiltinToolRequest(BaseModel):
    """Schema for creating a built-in tool from template."""
    builtin_name: str = Field(..., description="Name of built-in tool, e.g. 'Google Trends'")
    name: Optional[str] = Field(None, description="Custom display name for the tool (defaults to builtin_name)")
    description: Optional[str] = Field(
        None,
        description="Agent-facing explanation of what the tool does and when to use it (shown in the LLM system prompt). "
        "If omitted, the built-in template default is used.",
    )
    agent_id: Optional[int] = None  # Connect to agent immediately if provided
    # Knowledge Base tool: Qdrant collection / index name from a completed KB recipe (+ embedding metadata)
    knowledge_base_index: Optional[str] = Field(
        None, description="Index name (Qdrant collection) when builtin_name is 'Knowledge Base'"
    )
    embedding_model: Optional[str] = Field(None, description="API embedding model id recorded from the recipe run")
    embedding_provider: Optional[str] = Field(None, description="google | openai | huggingface")


class KnowledgeBaseIndexItem(BaseModel):
    """A Qdrant index produced by a completed Knowledge Base recipe run."""

    index_name: str
    embedding_model: str = "gemini-embedding-001"
    embedding_provider: str = "google"
    recipe_name: Optional[str] = None
    recipe_id: Optional[int] = None
    last_completed_run_id: Optional[str] = None


# Chat Schemas
class ChatMessage(BaseModel):
    """Schema for chat message."""
    role: str = Field(..., pattern="^(user|assistant|system)$")
    content: str = Field(..., min_length=1)


class ChatRequest(BaseModel):
    """Schema for chat request."""
    agent_id: int
    messages: List[ChatMessage]
    stream: bool = False
    include_trace: bool = False  # When True, response includes full execution trace
    idempotency_key: Optional[str] = None  # Client UUID; duplicate within ~30s returns cached body


class ChatTraceStep(BaseModel):
    """Single step in agent execution trace."""
    type: str  # e.g. system_prompt, conversation_history, user_question, agent_thinking, tool_call, tool_result, final_response
    content: str
    label: Optional[str] = None  # Human-readable label
    metadata: Optional[Dict[str, Any]] = None  # e.g. tool name and parameters for tool_call


class ChatResponse(BaseModel):
    """Schema for chat response."""
    response: str
    agent_id: int
    trace: Optional[List[ChatTraceStep]] = None  # Optional legacy inline trace
    langsmith_run_id: Optional[str] = None  # Root LangSmith run for this turn (store on assistant message)


# Recipe Schemas
class RecipeNode(BaseModel):
    """Schema for a workflow node in recipe canvas."""
    id: str
    tile_type: str
    label: str
    x: float = 0
    y: float = 0
    config: Dict[str, Any] = Field(default_factory=dict)


class RecipeEdge(BaseModel):
    """Schema for a workflow edge in recipe canvas."""
    id: str
    source: str
    target: str


class RecipeBase(BaseModel):
    """Base recipe schema."""
    name: str = Field(..., min_length=1, max_length=150)
    description: Optional[str] = None
    recipe_type: str = Field(..., min_length=1, max_length=100)
    use_default_template: bool = False
    nodes: List[RecipeNode] = Field(default_factory=list)
    edges: List[RecipeEdge] = Field(default_factory=list)
    settings: Dict[str, Any] = Field(default_factory=dict)


class RecipeCreate(RecipeBase):
    """Schema for creating a recipe."""
    pass


class RecipeUpdate(BaseModel):
    """Schema for updating a recipe."""
    name: Optional[str] = Field(None, min_length=1, max_length=150)
    description: Optional[str] = None
    recipe_type: Optional[str] = Field(None, min_length=1, max_length=100)
    use_default_template: Optional[bool] = None
    nodes: Optional[List[RecipeNode]] = None
    edges: Optional[List[RecipeEdge]] = None
    settings: Optional[Dict[str, Any]] = None


class RecipeResponse(RecipeBase):
    """Schema for recipe response."""
    id: int
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class RecipeRunResponse(BaseModel):
    """Schema for recipe run response."""
    id: int
    recipe_id: int
    run_id: str
    status: str
    stage_logs: List[Dict[str, Any]] = Field(default_factory=list)
    run_metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True




