"""LangGraph StateGraph agent orchestration with LangSmith tracing hooks."""
from __future__ import annotations

import asyncio
import json
import re
import uuid
from typing import Annotated, Any, AsyncIterator, Dict, List, Literal, TypedDict

import aioboto3
from botocore.config import Config
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tracers.run_collector import RunCollectorCallbackHandler
from langchain_ollama import ChatOllama
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from sqlalchemy.orm import Session

from app.agents.protocol import P, parse_first_tool_call
from app.core.config import settings
from app.models.database_models import Agent, Tool
from app.services.tool_executor import ToolExecutor


class AgentState(TypedDict):
    """Mutable graph state for one user turn (ephemeral)."""

    messages: Annotated[list[BaseMessage], add_messages]
    agent_id: str
    tool_iteration: int
    force_final: bool
    final_answer: str | None
    run_id: str | None


def _resolve_attached_tool(tool_by_name: dict[str, Tool], requested: str) -> Tool | None:
    req = (requested or "").strip()
    if not req:
        return None
    if (t := tool_by_name.get(req)):
        return t
    rlow = req.lower()
    for name, tool in tool_by_name.items():
        if (name or "").strip().lower() == rlow:
            return tool
    return None


class LangGraphExecutor:
    """Compiles and runs the agent tool loop as a LangGraph."""

    def __init__(self, db: Session):
        self.db = db
        self._llm_cache: Dict[str, BaseChatModel] = {}
        self._runtime_agent: Agent | None = None
        self._history_for_infer: list[BaseMessage] = []
        self._tool_by_name: dict[str, Tool] = {}
        self._compiled = self._compile_graph()

    # ------------------------------------------------------------------
    # LLM + Bedrock
    # ------------------------------------------------------------------

    def _llm_cache_key(self, agent: Agent) -> str:
        return f"{agent.id}::{agent.model}::{float(agent.temperature)}"

    def _get_llm(self, agent: Agent) -> BaseChatModel:
        model = agent.model
        temperature = float(agent.temperature)
        if model.startswith("bedrock:"):
            raise ValueError("Bedrock uses the async Bedrock path.")
        key = self._llm_cache_key(agent)
        if key not in self._llm_cache:
            if model.startswith("gemini-"):
                api_key = getattr(settings, "GOOGLE_API_KEY", None)
                if not api_key:
                    raise ValueError(
                        "GOOGLE_API_KEY is not set. Add it to .env from https://aistudio.google.com/apikey"
                    )
                from langchain_google_genai import ChatGoogleGenerativeAI

                self._llm_cache[key] = ChatGoogleGenerativeAI(
                    model=model,
                    api_key=api_key,
                    temperature=temperature,
                )
            else:
                self._llm_cache[key] = ChatOllama(
                    model=model,
                    base_url=settings.OLLAMA_BASE_URL,
                    temperature=temperature,
                )
        return self._llm_cache[key]

    def _bedrock_converse_request(
        self,
        model_id: str,
        prompt_messages: list[BaseMessage],
        temperature: float,
    ) -> dict[str, Any]:
        system_prompt = ""
        converse_messages: list[dict[str, Any]] = []
        for msg in prompt_messages:
            content = str(getattr(msg, "content", "") or "")
            if not content:
                continue
            if isinstance(msg, SystemMessage):
                system_prompt = system_prompt + "\n\n" + content if system_prompt else content
            elif isinstance(msg, HumanMessage):
                converse_messages.append({"role": "user", "content": [{"text": content}]})
            elif isinstance(msg, AIMessage):
                converse_messages.append({"role": "assistant", "content": [{"text": content}]})
        request: dict[str, Any] = {
            "modelId": model_id,
            "messages": converse_messages,
            "inferenceConfig": {"temperature": temperature},
        }
        if system_prompt:
            request["system"] = [{"text": system_prompt}]
        return request

    async def _invoke_bedrock(self, request: dict[str, Any]) -> str:
        session = aioboto3.Session()
        client_kwargs: dict[str, Any] = {
            "service_name": "bedrock-runtime",
            "region_name": settings.AWS_REGION,
            "config": Config(read_timeout=3600),
        }
        if settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY:
            client_kwargs["aws_access_key_id"] = settings.AWS_ACCESS_KEY_ID
            client_kwargs["aws_secret_access_key"] = settings.AWS_SECRET_ACCESS_KEY
        if settings.AWS_SESSION_TOKEN:
            client_kwargs["aws_session_token"] = settings.AWS_SESSION_TOKEN
        async with session.client(**client_kwargs) as client:
            response = await client.converse(**request)
        output = response.get("output", {}).get("message", {}).get("content", [])
        parts: list[str] = []
        for chunk in output:
            if isinstance(chunk, dict):
                t = chunk.get("text")
                if isinstance(t, str) and t:
                    parts.append(t)
        return "".join(parts).strip()

    async def _invoke_llm(self, agent: Agent, messages: list[BaseMessage], config: RunnableConfig) -> AIMessage:
        temperature = float(agent.temperature)
        if agent.model.startswith("bedrock:"):
            model_id = agent.model.split("bedrock:", 1)[1].strip()
            if not model_id:
                return AIMessage(content="Error: Bedrock model ID is empty.")
            req = self._bedrock_converse_request(model_id, messages, temperature)
            text = await asyncio.wait_for(
                self._invoke_bedrock(req),
                timeout=P.BEDROCK_TIMEOUT_SECONDS,
            )
            return self._sanitize_tool_call_message(AIMessage(content=text))

        llm = self._get_llm(agent)
        response = await asyncio.wait_for(
            llm.ainvoke(messages, config=config),
            timeout=P.LLM_TIMEOUT_SECONDS,
        )
        if not isinstance(response, BaseMessage):
            response = AIMessage(content=str(response))
        if isinstance(response, AIMessage):
            return self._sanitize_tool_call_message(response)
        return AIMessage(content=str(getattr(response, "content", "")))

    def _sanitize_tool_call_message(self, message: BaseMessage) -> BaseMessage:
        if not isinstance(message, AIMessage):
            return message
        content = getattr(message, "content", "") or ""
        if not isinstance(content, str) or P.TOOL_CALL_PREFIX not in content:
            return message
        parsed = parse_first_tool_call(content)
        if not parsed:
            return message
        tool_name, params = parsed
        extra = [s for s in (ln.strip() for ln in content.splitlines()) if s and not s.startswith(P.TOOL_CALL_PREFIX)]
        if extra:
            return message
        if params:
            return AIMessage(content=f'{P.TOOL_CALL_PREFIX}{tool_name}] | {json.dumps(params)}')
        return AIMessage(content=f"{P.TOOL_CALL_PREFIX}{tool_name}]")

    # ------------------------------------------------------------------
    # Context + history helpers (same behaviour as previous executor)
    # ------------------------------------------------------------------

    def _flatten_message_content(self, content: Any) -> str:
        if content is None:
            return ""
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for block in content:
                if isinstance(block, str):
                    parts.append(block)
                elif isinstance(block, dict):
                    t = block.get("text")
                    if isinstance(t, str):
                        parts.append(t)
            return "\n".join(parts)
        return str(content)

    def _normalize_messages(self, messages: List[BaseMessage]) -> list[BaseMessage]:
        clean: list[BaseMessage] = []
        for msg in messages:
            if isinstance(msg, BaseMessage):
                clean.append(msg)
            elif isinstance(msg, dict):
                role = msg.get("type", msg.get("role", "user"))
                content = msg.get("content", "")
                if role in ("user", "human"):
                    clean.append(HumanMessage(content=content))
                elif role in ("assistant", "ai"):
                    clean.append(AIMessage(content=content))
                elif role == "system":
                    clean.append(SystemMessage(content=content))
        return clean

    def _linear_user_assistant_messages(self, messages: list[BaseMessage]) -> list[BaseMessage]:
        return [m for m in messages if isinstance(m, (HumanMessage, AIMessage))]

    def _split_prior_and_latest_user(self, messages: list[BaseMessage]) -> tuple[list[BaseMessage], str]:
        linear = self._linear_user_assistant_messages(messages)
        if not linear:
            return [], "(No user message.)"
        if isinstance(linear[-1], HumanMessage):
            prior = linear[:-1]
            latest = str(getattr(linear[-1], "content", "") or "").strip()
            return prior, latest or "(empty)"
        last_user = ""
        for m in linear:
            if isinstance(m, HumanMessage):
                cu = str(getattr(m, "content", "") or "").strip()
                if cu:
                    last_user = cu
        return linear, last_user or "(No user message.)"

    def _format_turns_as_history_text(self, turns: list[BaseMessage]) -> str:
        lines: list[str] = []
        for msg in turns:
            if isinstance(msg, HumanMessage):
                lines.append(f"User: {msg.content}")
            elif isinstance(msg, AIMessage):
                lines.append(f"Assistant: {msg.content}")
        return "\n\n".join(lines).strip()

    def _trim_history_by_tokens(self, text: str, max_tokens: int) -> str:
        if not (text or "").strip():
            return ""
        try:
            import tiktoken

            enc = tiktoken.get_encoding("cl100k_base")
            ids = enc.encode(text)
            if len(ids) <= max_tokens:
                return text
            suffix = ids[-max_tokens:]
            return (
                enc.decode(suffix)
                + "\n\n[Earlier conversation history was trimmed to fit the model context limit.]"
            )
        except Exception:
            approx = max(max_tokens * 4, 1000)
            if len(text) <= approx:
                return text
            return text[-approx:] + "\n\n[Earlier conversation history was trimmed to fit the model context limit.]"

    def _build_system_prompt(self, agent: Agent, tools: List[Tool]) -> str:
        lines: list[str] = [
            (agent.system_prompt or "").rstrip(),
            "",
            "You have access to these tools:",
        ]
        for t in tools:
            lines.append(f"- {t.name}: {t.description}")
        lines.extend(
            [
                "",
                "To call a tool output exactly:",
                f'{P.TOOL_CALL_PREFIX}<tool name from the list above>] | {{"param": "value"}}',
                "When calling a tool, output ONLY that line.",
                "",
                P.HISTORY_BRIDGE,
            ]
        )
        return "\n".join(lines).strip()

    def _build_initial_messages(self, agent: Agent, tools: List[Tool], prior: list[BaseMessage], latest_q: str) -> list[BaseMessage]:
        out: list[BaseMessage] = [SystemMessage(content=self._build_system_prompt(agent, tools))]
        if prior:
            for msg in prior:
                if isinstance(msg, (HumanMessage, AIMessage)):
                    out.append(msg)
        out.append(
            HumanMessage(
                content=f"{P.QUESTION_BRIDGE}\n\n{latest_q}",
            )
        )
        return out

    def _tool_capabilities(self, tool: Tool | None) -> dict[str, Any]:
        if not tool:
            return {}
        cap = getattr(tool, "capabilities", None)
        if isinstance(cap, dict) and cap:
            return cap
        params = tool.parameters if isinstance(tool.parameters, dict) else {}
        inner = params.get("capabilities")
        if isinstance(inner, dict) and inner:
            return inner
        impl = (tool.implementation or "").strip()
        if impl:
            from tools.builtin.registry import BUILTIN_CAPABILITIES

            return dict(BUILTIN_CAPABILITIES.get(impl, {}))
        return {}

    def _get_latest_user_question(self, history: list[BaseMessage]) -> str:
        for msg in reversed(history):
            if isinstance(msg, HumanMessage):
                c = getattr(msg, "content", "") or ""
                if isinstance(c, str) and c.strip():
                    return c.strip()
        return "No explicit user question provided."

    def _extract_latest_image_id(self, history: list[BaseMessage]) -> str | None:
        pat = re.compile(re.escape(P.IMAGE_ID_MARKER) + r"([^\]]+)\]")
        for msg in reversed(history):
            content = str(getattr(msg, "content", "") or "")
            for m in reversed(pat.findall(content)):
                if (v := (m or "").strip()):
                    return v
        tr = self._extract_latest_tool_results(history)
        if tr:
            first = tr[0] if isinstance(tr[0], dict) else {}
            r = first.get("result", {}) if isinstance(first, dict) else {}
            gid = r.get("generated_image_id") if isinstance(r, dict) else None
            if isinstance(gid, str) and gid:
                return gid
        return None

    def _infer_missing_tool_params(self, tool: Tool | None, params: dict[str, Any], history: list[BaseMessage]) -> dict[str, Any]:
        merged = dict(params or {})
        if not tool:
            return merged
        caps = self._tool_capabilities(tool)
        latest = self._get_latest_user_question(history)
        for param in caps.get("param_defaults_from_user_message") or []:
            if not isinstance(merged.get(param), str) or not str(merged.get(param, "")).strip():
                merged[param] = latest
        if caps.get("inject_latest_image_id"):
            ip = str(caps.get("image_id_param") or "image_id")
            if not isinstance(merged.get(ip), str) or not str(merged.get(ip, "")).strip():
                if iid := self._extract_latest_image_id(history):
                    merged[ip] = iid
        for key in caps.get("inherit_parameter_defaults") or []:
            if key in merged and merged.get(key) not in (None, ""):
                continue
            raw = (tool.parameters or {}).get(key) if isinstance(tool.parameters, dict) else None
            if raw is None:
                continue
            merged[key] = (
                raw.strip().lower() in ("1", "true", "yes", "on")
                if key == "use_hybrid" and isinstance(raw, str)
                else raw
            )
        return merged

    def _extract_latest_tool_results(self, messages: list[BaseMessage]) -> list[dict[str, Any]] | None:
        for msg in reversed(messages):
            if not isinstance(msg, SystemMessage):
                continue
            content = self._flatten_message_content(getattr(msg, "content", "") or "")
            if not isinstance(content, str):
                continue
            if P.TOOL_RESULT_MARKER in content:
                json_text = content.split(P.TOOL_RESULT_MARKER, 1)[1].strip()
                if "\n\nUse the above tool result" in json_text:
                    json_text = json_text.split("\n\nUse the above tool result", 1)[0].strip()
                try:
                    parsed = json.loads(json_text)
                    if isinstance(parsed, list):
                        return parsed
                    if isinstance(parsed, dict):
                        return [parsed]
                except Exception:
                    return None
            m = re.search(
                r'Tool "([^"]+)" returned:\s*\n(\{[\s\S]*\})\s*\n\nContinue reasoning',
                content,
            )
            if m:
                try:
                    parsed = json.loads(m.group(2))
                    return [{"tool": m.group(1), "result": parsed}]
                except json.JSONDecodeError:
                    return [{"tool": m.group(1), "error": "invalid tool JSON"}]
            m = re.search(r'Tool "([^"]+)" failed:\s*(.+?)(?:\n\n|$)', content, re.DOTALL)
            if m:
                return [{"tool": m.group(1), "error": m.group(2).strip()}]
            m = re.search(
                r'Tool "([^"]+)" returned the following result:\s*\n(\{[\s\S]*\})\s*\n\nBased on this result',
                content,
            )
            if m:
                try:
                    parsed = json.loads(m.group(2))
                    return [{"tool": m.group(1), "result": parsed}]
                except json.JSONDecodeError:
                    pass
        return None

    def _build_fallback_answer_from_tool_result(self, history: list[BaseMessage]) -> str:
        latest_tool_results = self._extract_latest_tool_results(history)
        if not latest_tool_results:
            return "I could not generate a final answer from tool output."
        first = latest_tool_results[0] if isinstance(latest_tool_results[0], dict) else {}
        tool_name = first.get("tool") if isinstance(first, dict) else None
        result = first.get("result", {}) if isinstance(first, dict) else {}
        analysis = result.get("analysis") if isinstance(result, dict) else None
        notes = result.get("notes") if isinstance(result, dict) else None
        if isinstance(analysis, str) and analysis.strip():
            return analysis.strip()
        if isinstance(notes, str) and notes.strip() and "model returned no image output" not in notes.lower():
            return notes.strip()
        if isinstance(result, dict) and isinstance(result.get("error"), str) and result.get("error", "").strip():
            err = result["error"].strip()
            return f"{tool_name} failed: {err}" if tool_name else f"Tool failed: {err}"
        if isinstance(first, dict) and first.get("error"):
            err = str(first["error"]).strip()
            return f"{tool_name} failed: {err}" if tool_name else f"Tool failed: {err}"
        trends = result.get("trending_searches", []) if isinstance(result, dict) else []
        generated_url = result.get("generated_image_url") if isinstance(result, dict) else None
        generated_id = result.get("generated_image_id") if isinstance(result, dict) else None
        if isinstance(generated_url, str) and generated_url:
            lines = ["Image generated successfully."]
            if isinstance(generated_id, str) and generated_id:
                lines.append(f"{P.IMAGE_ID_MARKER}{generated_id}]")
            lines.append(f"{P.IMAGE_URL_MARKER}{generated_url}]")
            return "\n".join(lines)
        matches = result.get("matches") if isinstance(result, dict) else None
        if isinstance(matches, list) and matches:
            parts: list[str] = []
            for i, mm in enumerate(matches[:8], start=1):
                if not isinstance(mm, dict):
                    continue
                txt = mm.get("chunk_text")
                src = mm.get("document_name") or mm.get("chunk_id")
                score = mm.get("score")
                if isinstance(txt, str) and txt.strip():
                    head = f"[{i}]"
                    if isinstance(src, str) and src.strip():
                        head += f" ({src.strip()})"
                    if score is not None:
                        head += f" score={float(score):.4f}" if isinstance(score, (int, float)) else f" score={score}"
                    parts.append(f"{head}\n{txt.strip()[:1200]}")
            if parts:
                return "\n\n".join(parts)
        if isinstance(trends, list) and trends:
            names: list[str] = []
            for item in trends[:5]:
                if isinstance(item, str) and item.strip():
                    names.append(item.strip())
                elif isinstance(item, dict) and isinstance(item.get("query"), str) and item["query"].strip():
                    names.append(item["query"].strip())
            if names:
                return "Top current trends: " + ", ".join(names) + "."
        if isinstance(result, dict):
            cr = result.get("results")
            if isinstance(cr, list) and cr and isinstance(cr[0], dict):
                sn = cr[0].get("snippet")
                if isinstance(sn, str) and sn.strip():
                    return sn.strip()
        return "Tool executed, but returned no usable output."

    def _sanitize_user_visible_response(self, response: str, history: list[BaseMessage]) -> str:
        text = str(response or "")
        text = re.sub(
            r"(?mi)^\s*" + re.escape(P.TOOL_CALL_PREFIX) + r"[^\]]+\](?:\s*\|\s*\{[\s\S]*?\})?\s*$",
            "",
            text,
        )
        text = text.replace(P.TOOL_RESULT_MARKER, "")
        text = re.sub(r'(?mi)^\s*Tool "[^"]+" returned:\s*\{[\s\S]*?\}\s*$', "", text)
        text = re.sub(r'(?mi)^\s*Tool "[^"]+" failed:\s*.+$', "", text)
        text = re.sub(
            r"(?mi)^Based on the above instructions, answer the user's questions below\.?\s*$",
            "",
            text,
        )
        text = re.sub(
            r"(?im)^\s*.*(?:let\s+me\s+call|i(?:'| a)m\s+fetching|one\s+moment|please\s+wait).*$\n?",
            "",
            text,
        )
        text = re.sub(r"!\[[^\]]*\]\((?:data:image[^)]*|[^)]*)\)", "", text)
        if '"tool"' in text and '"result"' in text and text.strip().startswith("["):
            text = ""
        text = text.strip()
        latest_tool_results = self._extract_latest_tool_results(history)
        generated_url = generated_id = analysis = notes = None
        if latest_tool_results:
            first = latest_tool_results[0] if isinstance(latest_tool_results[0], dict) else {}
            result = first.get("result", {}) if isinstance(first, dict) else {}
            if isinstance(result, dict):
                generated_url = result.get("generated_image_url") if isinstance(result.get("generated_image_url"), str) else None
                generated_id = result.get("generated_image_id") if isinstance(result.get("generated_image_id"), str) else None
                analysis = result.get("analysis") if isinstance(result.get("analysis"), str) else None
                notes = result.get("notes") if isinstance(result.get("notes"), str) else None
        if isinstance(analysis, str) and analysis.strip() and re.search(r"(?i)\bfailed\b|pending", text):
            text = analysis.strip()
        if not text and isinstance(analysis, str) and analysis.strip():
            text = analysis.strip()
        if not text and isinstance(notes, str) and notes.strip():
            text = notes.strip()
        if generated_url and P.IMAGE_URL_MARKER not in text:
            ml = [f"{P.IMAGE_ID_MARKER}{generated_id}]"] if generated_id else []
            ml.append(f"{P.IMAGE_URL_MARKER}{generated_url}]")
            text = (text + "\n\n" + "\n".join(ml)).strip() if text else "\n".join(ml)
        if text:
            return text
        return self._build_fallback_answer_from_tool_result(history)

    async def _execute_tool_safe(self, tool: Tool, params: dict[str, Any]) -> tuple[Any | None, str | None]:
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(ToolExecutor.execute, tool, params),
                timeout=P.TOOL_TIMEOUT_SECONDS,
            )
            return result, None
        except asyncio.TimeoutError:
            return None, f"Tool execution timed out after {P.TOOL_TIMEOUT_SECONDS} seconds."
        except Exception as e:
            return None, str(e)

    # ------------------------------------------------------------------
    # Graph compilation
    # ------------------------------------------------------------------

    def _compile_graph(self):
        ex = self

        async def llm_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
            agent = ex._runtime_agent
            if not agent:
                raise RuntimeError("LangGraphExecutor._runtime_agent not set")
            ai = await ex._invoke_llm(agent, state["messages"], config)
            return {"messages": [ai]}

        def should_call_tool(state: AgentState) -> Literal["tool_node", "final_answer_node"]:
            messages = state["messages"]
            last = messages[-1] if messages else None
            if not isinstance(last, AIMessage):
                return "final_answer_node"
            content = ex._flatten_message_content(last.content) or ""
            if parse_first_tool_call(content) or P.TOOL_CALL_PATTERN.search(content):
                return "tool_node"
            return "final_answer_node"

        async def tool_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
            _ = config
            agent = ex._runtime_agent
            if not agent:
                raise RuntimeError("LangGraphExecutor._runtime_agent not set")
            messages = state["messages"]
            last = messages[-1]
            content = ex._flatten_message_content(getattr(last, "content", "")) if isinstance(last, AIMessage) else ""
            call = parse_first_tool_call(content)
            if not call:
                return {"messages": [SystemMessage(content="Tool parse failed.")], "tool_iteration": state["tool_iteration"] + 1}
            tool_name, params = call
            tool = _resolve_attached_tool(ex._tool_by_name, tool_name)
            if tool:
                params = ex._infer_missing_tool_params(tool, params, ex._history_for_infer)
                result, err = await ex._execute_tool_safe(tool, params)
                if err:
                    body = P.TOOL_ERROR_TEMPLATE.format(name=tool_name, error=err)
                else:
                    body = P.TOOL_SUCCESS_TEMPLATE.format(
                        name=tool_name,
                        result=json.dumps(result, indent=2, default=str),
                    )
            else:
                known = ", ".join(repr(n) for n in ex._tool_by_name.keys()) or "(none)"
                body = P.TOOL_ERROR_TEMPLATE.format(
                    name=tool_name,
                    error=f"Unknown tool: {tool_name}. Attached tools: {known}",
                )
            return {"messages": [SystemMessage(content=body)], "tool_iteration": state["tool_iteration"] + 1}

        async def iteration_guard_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
            _ = config
            n = state["tool_iteration"]
            if n >= P.MAX_TOOL_ITERATIONS:
                return {"messages": [SystemMessage(content=P.FORCE_FINAL)], "force_final": True}
            return {"force_final": False}

        def should_loop_or_finalize(state: AgentState) -> Literal["llm_node", "final_answer_node"]:
            return "final_answer_node" if state.get("force_final") else "llm_node"

        async def final_answer_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
            agent = ex._runtime_agent
            if not agent:
                raise RuntimeError("LangGraphExecutor._runtime_agent not set")
            messages = state["messages"]
            if state.get("force_final"):
                ai = await ex._invoke_llm(agent, messages, config)
                raw = ex._flatten_message_content(ai.content)
                hist = list(messages) + [ai]
                clean = ex._sanitize_user_visible_response(raw, hist)
                if not (clean or "").strip():
                    clean = ex._build_fallback_answer_from_tool_result(hist)
                out = clean.strip() or "No response generated."
                return {"final_answer": out, "messages": [ai]}
            last = messages[-1] if messages else None
            raw = ex._flatten_message_content(last.content) if isinstance(last, AIMessage) else ""
            clean = ex._sanitize_user_visible_response(raw, messages)
            if not (clean or "").strip():
                clean = ex._build_fallback_answer_from_tool_result(messages)
            out = clean.strip() or "No response generated."
            return {"final_answer": out}

        graph = StateGraph(AgentState)
        graph.add_node("llm_node", llm_node)
        graph.add_node("tool_node", tool_node)
        graph.add_node("iteration_guard", iteration_guard_node)
        graph.add_node("final_answer_node", final_answer_node)

        graph.set_entry_point("llm_node")
        graph.add_conditional_edges(
            "llm_node",
            should_call_tool,
            {"tool_node": "tool_node", "final_answer_node": "final_answer_node"},
        )
        graph.add_edge("tool_node", "iteration_guard")
        graph.add_conditional_edges(
            "iteration_guard",
            should_loop_or_finalize,
            {"llm_node": "llm_node", "final_answer_node": "final_answer_node"},
        )
        graph.add_edge("final_answer_node", END)
        return graph.compile()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def execute_async(
        self,
        agent: Agent,
        messages: List[BaseMessage],
        include_trace: bool = False,
    ) -> tuple[str, str, list[dict[str, Any]] | None]:
        """
        One graph.ainvoke per user turn.
        Returns (final_answer, langsmith_run_id, trace_optional).
        """
        _ = include_trace  # traces live in LangSmith; kept for API compatibility
        tools = self.db.query(Tool).filter(Tool.agent_id == agent.id).all()
        full = self._normalize_messages(messages)
        prior, latest_q = self._split_prior_and_latest_user(full)
        self._history_for_infer = list(prior) + [HumanMessage(content=latest_q)]
        self._tool_by_name = {t.name: t for t in tools}
        self._runtime_agent = agent

        initial_messages = self._build_initial_messages(agent, tools, prior, latest_q)
        run_uuid = uuid.uuid4()
        run_id_str = str(run_uuid)
        run_collector = RunCollectorCallbackHandler()
        config = RunnableConfig(
            run_name=f"agent:{agent.id}",
            run_id=run_uuid,
            tags=[f"agent:{agent.id}", f"model:{agent.model}"],
            metadata={"agent_id": agent.id, "model": agent.model},
            callbacks=[run_collector],
        )
        initial: AgentState = {
            "messages": initial_messages,
            "agent_id": str(agent.id),
            "tool_iteration": 0,
            "force_final": False,
            "final_answer": None,
            "run_id": run_id_str,
        }
        result = await self._compiled.ainvoke(initial, config=config)
        try:
            from langchain_core.tracers.langchain import wait_for_all_tracers

            wait_for_all_tracers()
        except Exception:
            pass
        persist_run_id = run_id_str
        for r in run_collector.traced_runs:
            if r.parent_run_id is None:
                persist_run_id = str(r.id)
                break
        else:
            if run_collector.traced_runs:
                persist_run_id = str(run_collector.traced_runs[0].id)
        final = (result.get("final_answer") or "").strip() or "No response generated."
        self._runtime_agent = None
        return final, persist_run_id, None

    async def execute(
        self,
        agent: Agent,
        messages: List[BaseMessage],
        stream: bool = False,
    ) -> AsyncIterator[str]:
        final, _rid, _ = await self.execute_async(agent, messages, include_trace=False)
        if stream and len(final) > 100:
            for i in range(0, len(final), 50):
                yield final[i : i + 50]
        else:
            yield final
