"""Registry of built-in tool implementations.

Maps built-in tool names (as stored in the Tool model) to executable functions.
When an agent invokes a built-in tool, we look up the name here and run the function.
"""
from typing import Any, Callable

from tools.builtin.google_trends import execute_google_trends
from tools.builtin.knowledge_base import execute_knowledge_base_search
from tools.builtin.nano_banana import execute_nano_banana
from tools.builtin.trend_context_search import execute_trend_context_search

# Canonical name for the Google Trends tool - must match what users create in DB
GOOGLE_TRENDS_NAME = "Google Trends"
TREND_CONTEXT_SEARCH_NAME = "Trend Context Search"
NANO_BANANA_NAME = "Nano Banana"
KNOWLEDGE_BASE_NAME = "Knowledge Base"

# Declarative hints for the agent loop (param backfill, optional image id) — not shown to the LLM.
BUILTIN_CAPABILITIES: dict[str, dict[str, Any]] = {
    TREND_CONTEXT_SEARCH_NAME: {"param_defaults_from_user_message": ["query"]},
    KNOWLEDGE_BASE_NAME: {
        "param_defaults_from_user_message": ["query"],
        "inherit_parameter_defaults": ["top_k", "use_hybrid"],
    },
    NANO_BANANA_NAME: {
        "param_defaults_from_user_message": ["prompt"],
        "inject_latest_image_id": True,
        "image_id_param": "image_id",
    },
    GOOGLE_TRENDS_NAME: {},
}

# Registry: tool name -> (description, parameters_schema, execute_fn)
BUILTIN_TOOL_REGISTRY: dict[str, tuple[str, dict[str, Any], Callable[..., dict]]] = {
    GOOGLE_TRENDS_NAME: (
        "Fetches recent trending searches from Google Trends for a given region (e.g., US, GB), capped at top 20.",
        {
            "type": "object",
            "properties": {
                "geo": {"type": "string", "description": "Geographic region code (e.g., US, GB)", "default": "US"},
                "limit": {
                    "type": "integer",
                    "description": "Number of trends to return (max 20).",
                    "default": 20,
                    "minimum": 1,
                    "maximum": 20,
                },
            },
        },
        execute_google_trends,
    ),
    TREND_CONTEXT_SEARCH_NAME: (
        "Searches recent web context for a trend keyword and returns compact evidence snippets.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Trend/topic keyword to investigate."},
                "geo": {"type": "string", "description": "Country code for search context (e.g., us, gb).", "default": "us"},
                "language": {"type": "string", "description": "Search language code (e.g., en).", "default": "en"},
                "max_results": {
                    "type": "integer",
                    "description": "How many results to return (max 8).",
                    "default": 5,
                    "minimum": 1,
                    "maximum": 8,
                },
                "time_period": {
                    "type": "string",
                    "description": "Recency filter: day, week, month, none.",
                    "default": "day",
                    "enum": ["day", "week", "month", "none"],
                },
            },
            "required": ["query"],
        },
        execute_trend_context_search,
    ),
    NANO_BANANA_NAME: (
        "Edits an uploaded image using an agent-generated prompt and returns a generated image URL.",
        {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Editing instruction prompt."},
                "image_id": {"type": "string", "description": "Uploaded/generated image id to edit (optional)."},
                "model": {
                    "type": "string",
                    "description": "Gemini image model id.",
                    "default": "gemini-2.5-flash-image",
                },
            },
            "required": ["prompt"],
        },
        execute_nano_banana,
    ),
    KNOWLEDGE_BASE_NAME: (
        "Search your uploaded knowledge base (Qdrant index from a Knowledge Base recipe). "
        "Uses the same embedding model as the recipe run that built the index.",
        {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Natural-language question or keywords to search for in the knowledge base.",
                },
                "top_k": {
                    "type": "integer",
                    "description": "Number of matching chunks to return (1–20).",
                    "default": 5,
                    "minimum": 1,
                    "maximum": 20,
                },
                "use_hybrid": {
                    "type": "boolean",
                    "description": (
                        "If true, merge dense vector search with full-text search on chunk text (RRF). "
                        "Defaults to the tool setting from Create Agent when omitted."
                    ),
                    "default": False,
                },
            },
            "required": ["query"],
        },
        execute_knowledge_base_search,
    ),
}


def get_builtin_tool_executor(name: str) -> Callable[..., dict] | None:
    """Get the executor function for a built-in tool by name."""
    entry = BUILTIN_TOOL_REGISTRY.get(name)
    return entry[2] if entry else None


def get_builtin_tool_schema(name: str) -> dict[str, Any] | None:
    """Get the parameters schema for a built-in tool."""
    entry = BUILTIN_TOOL_REGISTRY.get(name)
    return entry[1] if entry else None


def get_builtin_tool_description(name: str) -> str | None:
    """Get the description for a built-in tool."""
    entry = BUILTIN_TOOL_REGISTRY.get(name)
    return entry[0] if entry else None


def list_available_builtin_tools() -> list[dict[str, Any]]:
    """List all available built-in tools for creation."""
    return [
        {"name": name, "description": desc, "parameters": schema}
        for name, (desc, schema, _) in BUILTIN_TOOL_REGISTRY.items()
    ]
