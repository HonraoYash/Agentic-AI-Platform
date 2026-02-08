"""Service for executing tools (built-in and custom)."""
from typing import Any

from app.models.database_models import Tool
from tools.builtin.registry import get_builtin_tool_executor, list_available_builtin_tools


class ToolExecutor:
    """Executes tools and returns JSON-serializable results."""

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
        params = parameters or tool.parameters or {}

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
            try:
                return executor(**params)
            except Exception as e:
                return {"error": str(e), "tool": tool.name}

        if tool.tool_type == "custom":
            # Custom tools would execute implementation code - placeholder for now
            return {
                "error": "Custom tool execution not yet implemented",
                "tool": tool.name,
            }

        return {"error": f"Unknown tool type: {tool.tool_type}", "tool": tool.name}
