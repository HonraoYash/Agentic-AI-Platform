"""Protocol constants and helpers for prompt-based tool calling."""
from __future__ import annotations

import json
import re
from typing import Any


class AgentProtocol:
    TOOL_CALL_PREFIX = "[TOOL_CALL:"
    TOOL_CALL_PATTERN = re.compile(
        r"\[TOOL_CALL:\s*([^\]]+)\]\s*(?:\|\s*(\{.*\}))?\s*$",
        re.MULTILINE | re.DOTALL,
    )
    TOOL_RESULT_MARKER = "[TOOL RESULT]"
    IMAGE_ID_MARKER = "[IMAGE_ID:"
    IMAGE_URL_MARKER = "[IMAGE_URL:"

    MAX_TOOL_ITERATIONS = 10
    LLM_TIMEOUT_SECONDS = 60
    TOOL_TIMEOUT_SECONDS = 30
    BEDROCK_TIMEOUT_SECONDS = 120

    HISTORY_BRIDGE = "Below is the conversation history. Use it for context only."
    QUESTION_BRIDGE = (
        "Below is the user's current question. Think step by step. "
        "If a tool is needed, emit [TOOL_CALL:ToolName] | {params}. "
        "Output ONLY the tool-call line when calling a tool. "
        "If no tool is needed, produce your final answer directly."
    )
    TOOL_SUCCESS_TEMPLATE = (
        'Tool "{name}" returned:\n{result}\n\n'
        "Continue reasoning. If this answers the question, give your final answer. "
        "If another tool is needed, call it."
    )
    TOOL_ERROR_TEMPLATE = (
        'Tool "{name}" failed: {error}\n\n'
        "Decide whether to retry with different parameters, use a different tool, "
        "or answer from the context you already have."
    )
    FORCE_FINAL = (
        "You have reached the tool call limit. "
        "Produce your final answer now using only the context gathered so far. "
        "Do not call any more tools."
    )


P = AgentProtocol  # alias for shared constants


def parse_first_tool_call(content: str) -> tuple[str, dict[str, Any]] | None:
    """Parse the first [TOOL_CALL:...] line; JSON params use first balanced { ... } on the line."""
    if not content or P.TOOL_CALL_PREFIX not in content:
        return None
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line.startswith(P.TOOL_CALL_PREFIX):
            continue
        inner = line[len(P.TOOL_CALL_PREFIX) :]
        if "]" not in inner:
            continue
        name_part, rest = inner.split("]", 1)
        tool_name = name_part.strip()
        params: dict[str, Any] = {}
        rest = rest.strip()
        if rest.startswith("|"):
            json_part = rest[1:].strip()
            if json_part:
                blob = _first_json_object(json_part)
                if blob:
                    try:
                        parsed = json.loads(blob)
                        if isinstance(parsed, dict):
                            params = parsed
                    except json.JSONDecodeError:
                        pass
        if tool_name:
            return tool_name, params
    return None


def _first_json_object(text: str) -> str | None:
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    for i, ch in enumerate(text[start:], start=start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None
