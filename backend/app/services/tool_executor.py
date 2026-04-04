"""Service for executing tools (built-in and custom)."""
from typing import Any

from app.models.database_models import Tool
from tools.builtin.registry import get_builtin_tool_executor, list_available_builtin_tools

# Keys that belong to a JSON Schema document, not runtime tool arguments
_JSON_SCHEMA_TOP_KEYS = frozenset(
    {"type", "properties", "required", "additionalProperties", "definitions", "$schema", "anyOf", "oneOf", "allOf"}
)


class ToolExecutor:
    """Executes tools and returns JSON-serializable results."""

    @staticmethod
    def _merge_builtin_runtime_params(tool: Tool, parameters: dict[str, Any] | None) -> dict[str, Any]:
        """Merge LLM-supplied args with values bound at tool creation (e.g. Qdrant collection name)."""
        merged: dict[str, Any] = dict(parameters or {})
        stored = tool.parameters if isinstance(tool.parameters, dict) else {}
        for k, v in stored.items():
            if k in _JSON_SCHEMA_TOP_KEYS:
                continue
            if k not in merged:
                merged[k] = v
        return merged

    @staticmethod
    def execute(tool: Tool, parameters: dict[str, Any] | None = None) -> dict[str, Any]:
        """
        Execute a tool and return the result.

        Args:
            tool: The Tool model (DB record).
            parameters: Optional parameters to pass (e.g., geo for Google Trends).
                       If None, uses tool.parameters or empty dict.

        Returns:
            Dict with result (trending_searches, etc.) or error info.
        """
        if tool.tool_type == "builtin":
            # Look up by implementation (builtin type, e.g. "Google Trends") when set, else by name
            builtin_key = (tool.implementation or tool.name).strip()
            executor = get_builtin_tool_executor(builtin_key)
            if not executor:
                available = [t["name"] for t in list_available_builtin_tools()]
                return {
                    "error": f"Unknown built-in tool: '{builtin_key}'",
                    "available_builtin_tools": available,
                }
            params = ToolExecutor._merge_builtin_runtime_params(tool, parameters)
            try:
                return executor(**params)
            except Exception as e:
                return {"error": str(e), "tool": tool.name}

        params = parameters or tool.parameters or {}

        if tool.tool_type == "custom":
            # Custom tools would execute implementation code - placeholder for now
            return {
                "error": "Custom tool execution not yet implemented",
                "tool": tool.name,
            }

        return {"error": f"Unknown tool type: {tool.tool_type}", "tool": tool.name}
