"""LangGraph executor service with Ollama and Gemini integration."""
import asyncio
import json
import re
from typing import List, Dict, Any, Optional, AsyncIterator, Annotated, TypedDict
from langchain_ollama import ChatOllama
from langgraph.graph import StateGraph, END
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage
from langchain_core.language_models import BaseChatModel
from app.core.config import settings
from app.models.database_models import Agent, Tool
from app.services.tool_executor import ToolExecutor
from sqlalchemy.orm import Session
from botocore.config import Config
import boto3

# Pattern for prompt-based tool invocation (Ollama doesn't support native tool calling)
TOOL_CALL_PATTERN = re.compile(r"\[TOOL_CALL:\s*([^\]]+)\]\s*(?:\|\s*(\{[^}]*\}))?")
IMAGE_ID_PATTERN = re.compile(r"\[IMAGE_ID:([^\]]+)\]")

# Hard-coded chat wrappers (appended after the agent's system prompt on every turn).
CHAT_HISTORY_INTRO = (
    "Below is the conversation history with the user, consider this while generating the response"
)
CHAT_QUESTION_INTRO = (
    "Below is the question asked by the user, considering the above instructions (system prompt), "
    "conversation history and the below user question."
)


def _resolve_attached_tool(tool_by_name: dict[str, Tool], requested: str) -> Tool | None:
    """Match planner output to a DB tool row (exact name, then case-insensitive)."""
    req = (requested or "").strip()
    if not req:
        return None
    t = tool_by_name.get(req)
    if t:
        return t
    rlow = req.lower()
    for name, tool in tool_by_name.items():
        if (name or "").strip().lower() == rlow:
            return tool
    return None


class LangGraphExecutor:
    """Executor for running LangGraph agents with Ollama or Gemini."""

    def __init__(self, db: Session):
        """Initialize the executor with database session."""
        self.db = db
        self._llm_cache: Dict[str, BaseChatModel] = {}
        self._bedrock_client = None

    def _get_llm(self, model: str, temperature: float = 0.7) -> BaseChatModel:
        """Get or create LLM instance (Ollama or Gemini based on model ID)."""
        if model.startswith("bedrock:"):
            raise ValueError("Bedrock models are invoked through the Bedrock runtime path.")

        cache_key = f"{model}_{temperature}"
        if cache_key not in self._llm_cache:
            if model.startswith("gemini-"):
                # Use Google AI (Gemini)
                api_key = getattr(settings, "GOOGLE_API_KEY", None)
                if not api_key:
                    raise ValueError(
                        "GOOGLE_API_KEY is not set. Add it to .env from https://aistudio.google.com/apikey"
                    )
                from langchain_google_genai import ChatGoogleGenerativeAI

                self._llm_cache[cache_key] = ChatGoogleGenerativeAI(
                    model=model,
                    api_key=api_key,
                    temperature=temperature,
                )
            else:
                # Use Ollama
                self._llm_cache[cache_key] = ChatOllama(
                    model=model,
                    base_url=settings.OLLAMA_BASE_URL,
                    temperature=temperature,
                )
        return self._llm_cache[cache_key]

    def _get_bedrock_client(self):
        """Get or create Bedrock Runtime client."""
        if self._bedrock_client is None:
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

            self._bedrock_client = boto3.client(
                **client_kwargs,
            )
        return self._bedrock_client

    def _invoke_bedrock_sync(
        self,
        model_id: str,
        prompt_messages: list[BaseMessage],
        temperature: float,
    ) -> str:
        """Invoke Bedrock Converse API synchronously and return assistant text."""
        system_prompt = ""
        converse_messages: list[dict[str, Any]] = []

        for msg in prompt_messages:
            content = str(getattr(msg, "content", "") or "")
            if not content:
                continue
            if isinstance(msg, SystemMessage):
                if system_prompt:
                    system_prompt += "\n\n" + content
                else:
                    system_prompt = content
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

        client = self._get_bedrock_client()
        response = client.converse(**request)
        output = response.get("output", {}).get("message", {}).get("content", [])
        text_chunks: list[str] = []
        for chunk in output:
            if isinstance(chunk, dict):
                text = chunk.get("text")
                if isinstance(text, str) and text:
                    text_chunks.append(text)
        return "".join(text_chunks).strip()
    
    def _build_agent_graph(self, agent: Agent, tools: List[Tool]):
        """Build LangGraph agent workflow."""
        # Define state schema
        class State(TypedDict):
            messages: Annotated[list[BaseMessage], add_messages]
        
        # Create state graph
        workflow = StateGraph(State)
        
        # Add nodes
        workflow.add_node("agent", self._agent_node(agent, tools))
        workflow.add_node("tools", self._tools_node(tools))
        
        # Define edges
        workflow.set_entry_point("agent")
        workflow.add_conditional_edges(
            "agent",
            self._should_use_tools,
            {
                "tools": "tools",
                "end": END
            }
        )
        workflow.add_edge("tools", "agent")
        
        return workflow.compile()
    
    def _agent_node(self, agent: Agent, tools: List[Tool]):
        """Agent node that processes messages."""
        async def node(state: Dict[str, Any]) -> Dict[str, Any]:
            try:
                llm = self._get_llm(agent.model, float(agent.temperature))
                
                # Build messages with system prompt
                # Format: System prompt + separator instruction + user messages
                messages = state.get("messages", []) if isinstance(state, dict) else (state if isinstance(state, list) else [])
                
                # Ensure all messages are proper BaseMessage objects
                clean_messages = []
                for msg in messages:
                    if isinstance(msg, dict):
                        # Convert dict to proper message type
                        role = msg.get("type", msg.get("role", "user"))
                        content = msg.get("content", "")
                        if role == "user" or role == "human":
                            clean_messages.append(HumanMessage(content=content))
                        elif role == "assistant" or role == "ai":
                            clean_messages.append(AIMessage(content=content))
                        elif role == "system":
                            clean_messages.append(SystemMessage(content=content))
                    elif isinstance(msg, BaseMessage):
                        clean_messages.append(msg)

                # If a tool result is present, enforce strict grounding on tool output only.
                grounding_instruction = ""
                latest_tool_results = self._extract_latest_tool_results(clean_messages)
                if latest_tool_results is not None:
                    grounding_instruction = self._build_tool_grounding_instruction(latest_tool_results)

                latest_user_question = self._get_latest_user_question(clean_messages)
                
                # Add tool instructions when agent has tools
                tools_instruction = ""
                if tools:
                    tool_descs = "\n".join(
                        f"- {t.name}: {t.description}" for t in tools
                    )
                    tools_instruction = f"""

You have access to these tools (each line is: tool name, then what it does):
{tool_descs}

To invoke a tool, output exactly on its own line: [TOOL_CALL:ToolName]
ToolName MUST match the text before the first ":" on one of the lines above (exact spelling).
Example: [TOOL_CALL:Google Trends]
When you emit a tool call, output ONLY the tool-call line(s) and nothing else.
The tool result will be provided in the next message. Use it to answer the user."""

                # Create enhanced system prompt with separator instruction
                enhanced_system_prompt = f"""{agent.system_prompt}{tools_instruction}

{grounding_instruction}

Latest user question (highest priority to answer):
{latest_user_question}

Based on the above instructions, answer the user's questions below."""
                
                # Ensure system message is first
                if not clean_messages or not isinstance(clean_messages[0], SystemMessage):
                    clean_messages = [SystemMessage(content=enhanced_system_prompt)] + clean_messages
                else:
                    # Replace existing system message with enhanced one
                    clean_messages[0] = SystemMessage(content=enhanced_system_prompt)
                
                # Invoke LLM
                response = await llm.ainvoke(clean_messages)
                
                # Ensure response is a proper message object
                if not isinstance(response, BaseMessage):
                    response = AIMessage(content=str(response))

                # Enforce strict tool-call turn format: if a tool is being called,
                # keep only canonical [TOOL_CALL:...] lines and drop any extra text.
                response = self._sanitize_tool_call_message(response)
                
                return {"messages": [response]}
            except Exception as e:
                # Return error message if LLM call fails
                import traceback
                error_content = f"I apologize, but I encountered an error: {str(e)}"
                print(f"Agent node error: {error_content}\n{traceback.format_exc()}")
                error_msg = AIMessage(content=error_content)
                return {"messages": [error_msg]}
        return node

    def _sanitize_tool_call_message(self, message: BaseMessage) -> BaseMessage:
        """If message contains tool calls, keep only canonical tool-call lines."""
        if not isinstance(message, AIMessage):
            return message
        content = getattr(message, "content", "") or ""
        if not isinstance(content, str) or "[TOOL_CALL:" not in content:
            return message

        matches = TOOL_CALL_PATTERN.findall(content)
        if not matches:
            return message

        fallback_params = self._extract_json_dict_from_text(content)
        sanitized_lines = []
        for idx, match in enumerate(matches):
            tool_name = match[0].strip()
            params_str = match[1].strip() if len(match) > 1 and match[1] else ""
            if not params_str and idx == 0 and fallback_params:
                params_str = json.dumps(fallback_params)
            if params_str:
                sanitized_lines.append(f"[TOOL_CALL:{tool_name}] | {params_str}")
            else:
                sanitized_lines.append(f"[TOOL_CALL:{tool_name}]")

        return AIMessage(content="\n".join(sanitized_lines))

    def _extract_json_dict_from_text(self, text: str) -> dict[str, Any] | None:
        """Extract the first valid JSON object from free-form text."""
        if not isinstance(text, str) or "{" not in text or "}" not in text:
            return None
        for candidate in re.findall(r"\{[\s\S]*?\}", text):
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                continue
        return None

    def _flatten_message_content(self, content: Any) -> str:
        """Normalize LangChain / provider message content to a single string."""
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

    def _extract_latest_tool_results(self, messages: list[BaseMessage]) -> list[dict[str, Any]] | None:
        """Extract JSON payload from the latest [TOOL RESULT] system message."""
        for msg in reversed(messages):
            if not isinstance(msg, SystemMessage):
                continue
            raw = getattr(msg, "content", "") or ""
            content = self._flatten_message_content(raw)
            if not isinstance(content, str) or "[TOOL RESULT]" not in content:
                continue
            json_text = content.split("[TOOL RESULT]", 1)[1].strip()
            if "\n\nUse the above tool result to answer the user." in json_text:
                json_text = json_text.split("\n\nUse the above tool result to answer the user.", 1)[0].strip()
            # Strip accidental markdown fences some models echo back
            if json_text.startswith("```"):
                json_text = re.sub(r"^```(?:json)?\s*", "", json_text, flags=re.IGNORECASE)
                json_text = re.sub(r"\s*```\s*$", "", json_text)
            try:
                parsed = json.loads(json_text)
                if isinstance(parsed, list):
                    return parsed
                if isinstance(parsed, dict):
                    return [parsed]
            except Exception:
                return None
        return None

    def _build_tool_grounding_instruction(self, tool_results: list[dict[str, Any]]) -> str:
        """Build strict grounding instructions so the model cannot fabricate tool outputs."""
        has_error = False
        has_data = False

        for item in tool_results:
            if not isinstance(item, dict):
                continue
            if item.get("error"):
                has_error = True
            result = item.get("result")
            if isinstance(result, dict):
                if result.get("error"):
                    has_error = True
                trending_searches = result.get("trending_searches")
                if isinstance(trending_searches, list) and len(trending_searches) > 0:
                    has_data = True
                matches = result.get("matches")
                if isinstance(matches, list) and len(matches) > 0:
                    has_data = True
                context_results = result.get("results")
                if isinstance(context_results, list) and len(context_results) > 0:
                    has_data = True
                if isinstance(result.get("analysis"), str) and result.get("analysis", "").strip():
                    has_data = True
                if isinstance(result.get("generated_image_url"), str) and result.get("generated_image_url"):
                    has_data = True

        if has_error or not has_data:
            return (
                "CRITICAL TOOL GROUNDING RULES:\n"
                "- A tool was called but returned an error or no usable data.\n"
                "- Do NOT fabricate trends, reasons, or facts.\n"
                "- Explicitly state that live tool data could not be retrieved and include the tool error details.\n"
                "- Answer only the user's latest question directly; do not add extra sections/questions."
            )

        return (
            "CRITICAL TOOL GROUNDING RULES:\n"
            "- Use ONLY facts present in the latest [TOOL RESULT] payload.\n"
            "- Do NOT add invented trends, background explanations, or extra claims not present in tool output.\n"
            "- If a requested field is missing, say it is unavailable in the tool response.\n"
            "- Answer only the user's latest question directly; do not invent additional questions or template sections.\n"
            "- Match requested granularity exactly (e.g., if user asks for one topic, return one topic).\n"
            "- If tool result contains generated_image_url, include [IMAGE_URL:<url>] and [IMAGE_ID:<id>] in your final answer."
        )

    def _get_latest_user_question(self, messages: list[BaseMessage]) -> str:
        """Return the latest user message for explicit answer-targeting in prompt context."""
        for msg in reversed(messages):
            if isinstance(msg, HumanMessage):
                content = getattr(msg, "content", "") or ""
                if isinstance(content, str) and content.strip():
                    return content.strip()
        return "No explicit user question provided."

    def _linear_user_assistant_messages(self, messages: list[BaseMessage]) -> list[BaseMessage]:
        """Ordered user/assistant turns only (no system)."""
        out: list[BaseMessage] = []
        for msg in messages:
            if isinstance(msg, (HumanMessage, AIMessage)):
                out.append(msg)
        return out

    def _split_prior_and_latest_user(self, messages: list[BaseMessage]) -> tuple[list[BaseMessage], str]:
        """Prior turns vs latest user text; history for the model lives in the system prompt."""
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
            approx_chars = max(max_tokens * 4, 1000)
            if len(text) <= approx_chars:
                return text
            return (
                text[-approx_chars:]
                + "\n\n[Earlier conversation history was trimmed to fit the model context limit.]"
            )

    def _build_runtime_system_prompt(
        self,
        agent: Agent,
        tools: List[Tool],
        prior_turns: list[BaseMessage],
        latest_user_question: str,
        branch_messages: list[BaseMessage],
        allow_tool_calls: bool,
    ) -> str:
        """Build runtime system: agent prompt + tools/grounding + fixed history/question blocks."""
        history_raw = self._format_turns_as_history_text(prior_turns)
        max_tok = int(getattr(settings, "CHAT_HISTORY_MAX_TOKENS", 8000) or 8000)
        history_text = self._trim_history_by_tokens(history_raw, max_tok)
        if not history_text.strip():
            history_text = "(No prior messages.)"

        grounding_instruction = ""
        latest_tool_results = self._extract_latest_tool_results(branch_messages)
        if latest_tool_results is not None:
            grounding_instruction = self._build_tool_grounding_instruction(latest_tool_results)

        tools_instruction = ""
        if allow_tool_calls and tools:
            tool_descs = "\n".join(f"- {t.name}: {t.description}" for t in tools)
            tools_instruction = f"""

You have access to these tools (each line is: tool name, then what it does — use this to decide if a tool is appropriate):
{tool_descs}

If tool data is needed, emit exactly: [TOOL_CALL:ToolName] (optional params JSON).
The ToolName MUST be copied character-for-character from the text before the first ":" on one of the lines above
(do not invent, translate, or rename tools — e.g. if the line is "- My KB: ..." then use [TOOL_CALL:My KB]).
When emitting a tool call, output ONLY tool-call line(s).
If a tool needs parameters, include inline JSON on the same line:
[TOOL_CALL:ToolName] | {{"key":"value"}}
For Trend Context Search, ALWAYS provide query, e.g.:
[TOOL_CALL:Trend Context Search] | {{"query":"baseball"}}
For Nano Banana, ALWAYS provide prompt.
If user uploaded an image, also include image_id from [IMAGE_ID:...] markers in history.
For Knowledge Base search, ALWAYS provide query (the question or keywords), e.g.:
[TOOL_CALL:Knowledge Base] | {{"query":"What is attention in transformers?"}}"""
        else:
            tools_instruction = """

Do NOT call any tools in this turn.
Return only the final user-facing answer based on conversation context and latest [TOOL RESULT] if available.
If any earlier instruction conflicts with the user's latest question, prioritize answering the latest question exactly.
Do NOT explain tool decisions, planning steps, or internal reasoning.
Do NOT mention whether you invoked or skipped a tool unless the user explicitly asked about tools/traces."""

        parts: list[str] = [(agent.system_prompt or "").rstrip()]
        if tools_instruction.strip():
            parts.append(tools_instruction.strip())
        if grounding_instruction.strip():
            parts.append(grounding_instruction.strip())
        parts.extend(
            [
                CHAT_HISTORY_INTRO,
                history_text,
                CHAT_QUESTION_INTRO,
                (latest_user_question or "").strip() or "(empty)",
            ]
        )
        return "\n\n".join(parts).strip()

    async def _invoke_with_system_prompt(
        self,
        agent: Agent,
        system_prompt: str,
        branch_messages: list[BaseMessage],
    ) -> AIMessage:
        """Single LLM call: one system message + in-turn branch messages only (no duplicate chat history)."""
        temperature = float(agent.temperature)
        prompt_messages: list[BaseMessage] = [SystemMessage(content=system_prompt)] + branch_messages
        if agent.model.startswith("bedrock:"):
            model_id = agent.model.split("bedrock:", 1)[1].strip()
            if not model_id:
                return AIMessage(content="Error: Bedrock model ID is empty.")
            text = await asyncio.to_thread(
                self._invoke_bedrock_sync,
                model_id,
                prompt_messages,
                temperature,
            )
            return self._sanitize_tool_call_message(AIMessage(content=text))

        llm = self._get_llm(agent.model, temperature)
        response = await llm.ainvoke(prompt_messages)
        if not isinstance(response, BaseMessage):
            response = AIMessage(content=str(response))
        if isinstance(response, AIMessage):
            return self._sanitize_tool_call_message(response)
        return AIMessage(content=str(getattr(response, "content", "")))

    def _extract_first_tool_call(self, content: str) -> tuple[str, dict[str, Any]] | None:
        """Parse first tool call from assistant content."""
        matches = TOOL_CALL_PATTERN.findall(content or "")
        if not matches:
            return None
        tool_name = matches[0][0].strip()
        params_str = matches[0][1].strip() if len(matches[0]) > 1 and matches[0][1] else ""
        params: dict[str, Any] = {}
        if params_str:
            try:
                parsed = json.loads(params_str)
                if isinstance(parsed, dict):
                    params = parsed
            except json.JSONDecodeError:
                params = {}
        elif isinstance(content, str):
            parsed = self._extract_json_dict_from_text(content)
            if parsed:
                params = parsed
        return tool_name, params

    def _build_fallback_answer_from_tool_result(self, history: list[BaseMessage]) -> str:
        """Deterministic fallback answer when model fails to produce final response."""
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
        if isinstance(result, dict) and isinstance(result.get("error"), str) and result.get("error").strip():
            err = result.get("error").strip()
            if tool_name:
                return f"{tool_name} failed: {err}"
            return f"Tool failed: {err}"
        trends = result.get("trending_searches", []) if isinstance(result, dict) else []
        generated_url = result.get("generated_image_url") if isinstance(result, dict) else None
        generated_id = result.get("generated_image_id") if isinstance(result, dict) else None
        if isinstance(generated_url, str) and generated_url:
            lines = ["Image generated successfully."]
            if isinstance(generated_id, str) and generated_id:
                lines.append(f"[IMAGE_ID:{generated_id}]")
            lines.append(f"[IMAGE_URL:{generated_url}]")
            return "\n".join(lines)
        matches = result.get("matches") if isinstance(result, dict) else None
        if isinstance(matches, list) and matches:
            parts: list[str] = []
            for i, m in enumerate(matches[:8], start=1):
                if not isinstance(m, dict):
                    continue
                txt = m.get("chunk_text")
                src = m.get("document_name") or m.get("chunk_id")
                score = m.get("score")
                if isinstance(txt, str) and txt.strip():
                    head = f"[{i}]"
                    if isinstance(src, str) and src.strip():
                        head += f" ({src.strip()})"
                    if score is not None:
                        if isinstance(score, (int, float)):
                            head += f" score={float(score):.4f}"
                        else:
                            head += f" score={score}"
                    parts.append(f"{head}\n{txt.strip()[:1200]}")
            if parts:
                return "\n\n".join(parts)
        if isinstance(trends, list) and trends:
            trend_names: list[str] = []
            for item in trends[:5]:
                if isinstance(item, str) and item.strip():
                    trend_names.append(item.strip())
                elif isinstance(item, dict):
                    q = item.get("query")
                    if isinstance(q, str) and q.strip():
                        trend_names.append(q.strip())
            if trend_names:
                return "Top current trends: " + ", ".join(trend_names) + "."
        if isinstance(result, dict):
            context_results = result.get("results")
            if isinstance(context_results, list) and context_results:
                first_item = context_results[0] if isinstance(context_results[0], dict) else {}
                snippet = first_item.get("snippet") if isinstance(first_item, dict) else None
                if isinstance(snippet, str) and snippet.strip():
                    return snippet.strip()
        return "Tool executed, but returned no usable output."

    def _extract_latest_image_id(self, history: list[BaseMessage]) -> str | None:
        """Extract latest image id marker from message history."""
        for msg in reversed(history):
            content = str(getattr(msg, "content", "") or "")
            if not content:
                continue
            for match in reversed(IMAGE_ID_PATTERN.findall(content)):
                value = (match or "").strip()
                if value:
                    return value
        latest_tool_results = self._extract_latest_tool_results(history)
        if latest_tool_results:
            first = latest_tool_results[0] if isinstance(latest_tool_results[0], dict) else {}
            result = first.get("result", {}) if isinstance(first, dict) else {}
            generated_id = result.get("generated_image_id") if isinstance(result, dict) else None
            if isinstance(generated_id, str) and generated_id:
                return generated_id
        return None

    def _infer_missing_tool_params(
        self,
        tool_name: str,
        params: dict[str, Any],
        history: list[BaseMessage],
        tool_implementation: str | None = None,
    ) -> dict[str, Any]:
        """Fill missing required params using conversation context."""
        merged = dict(params or {})
        latest_question = self._get_latest_user_question(history)
        tool_key = (tool_implementation or tool_name or "").strip().lower()
        if tool_key == "trend context search":
            if not isinstance(merged.get("query"), str) or not merged.get("query", "").strip():
                merged["query"] = latest_question
        if tool_key == "knowledge base":
            if not isinstance(merged.get("query"), str) or not merged.get("query", "").strip():
                merged["query"] = latest_question
        is_image_tool = tool_key == "nano banana" or ("image" in tool_key and "generator" in tool_key)
        if is_image_tool:
            if not isinstance(merged.get("prompt"), str) or not merged.get("prompt", "").strip():
                merged["prompt"] = latest_question
            if not isinstance(merged.get("image_id"), str) or not merged.get("image_id", "").strip():
                latest_image_id = self._extract_latest_image_id(history)
                if latest_image_id:
                    merged["image_id"] = latest_image_id
        return merged

    def _auto_select_tool_call(
        self,
        tools: list[Tool],
        history: list[BaseMessage],
    ) -> tuple[str, dict[str, Any]] | None:
        """Fallback auto tool-call selection for obvious intents."""
        by_impl: dict[str, Tool] = {}
        by_name: dict[str, Tool] = {}
        for t in tools:
            by_name[t.name] = t
            key = (t.implementation or t.name or "").strip().lower()
            if key:
                by_impl[key] = t
        latest_question = self._get_latest_user_question(history).strip()
        lower_q = latest_question.lower()

        google_trends_tool = by_impl.get("google trends") or by_name.get("Google Trends")
        trend_tool = by_impl.get("trend context search") or by_name.get("Trend Context Search")
        if trend_tool and "trend" in lower_q and "why" in lower_q:
            query = latest_question
            quoted = re.findall(r'"([^"]+)"|\'([^\']+)\'', latest_question)
            if quoted:
                first = quoted[0][0] or quoted[0][1]
                if first:
                    query = first
            else:
                m = re.search(r"why\s+is\s+(.+?)\s+trending", lower_q)
                if m:
                    query = m.group(1).strip()
            return (trend_tool.name, {"query": query})

        if google_trends_tool:
            asks_for_trends = any(
                token in lower_q
                for token in ("global trends", "latest trends", "what are some trends", "what are global trends")
            )
            if asks_for_trends:
                return (google_trends_tool.name, {"geo": "US", "limit": 20})

        kb_tool = by_impl.get("knowledge base") or by_name.get("Knowledge Base")
        if kb_tool and any(
            phrase in lower_q
            for phrase in (
                "knowledge base",
                "my documents",
                "my index",
                "in the lecture",
                "in the pdf",
                "what does the material say",
                "according to the notes",
            )
        ):
            kbp = kb_tool.parameters if isinstance(kb_tool.parameters, dict) else {}
            try:
                tk = max(1, min(20, int(kbp.get("top_k", 5))))
            except (TypeError, ValueError):
                tk = 5
            uh = kbp.get("use_hybrid", False)
            if isinstance(uh, str):
                uh = uh.strip().lower() in ("1", "true", "yes", "on")
            else:
                uh = bool(uh)
            return (kb_tool.name, {"query": latest_question, "top_k": tk, "use_hybrid": uh})

        nano_tool = by_impl.get("nano banana") or by_name.get("Nano Banana")
        if not nano_tool:
            for t in tools:
                key = (t.implementation or t.name or "").strip().lower()
                if "image" in key and "generator" in key:
                    nano_tool = t
                    break
        if nano_tool and self._extract_latest_image_id(history):
            if any(k in lower_q for k in ("edit", "image", "photo", "make", "change", "style")):
                return (nano_tool.name, {"prompt": latest_question})

        return None

    def _sanitize_user_visible_response(self, response: str, history: list[BaseMessage]) -> str:
        """Strip orchestration markers from assistant output before returning to UI."""
        text = str(response or "")
        # Remove tool-call lines completely.
        text = re.sub(r"(?mi)^\s*\[TOOL_CALL:[^\]]+\](?:\s*\|\s*\{[^}]*\})?\s*$", "", text)
        # Remove accidental tool-result blocks if echoed by the model.
        text = text.replace("[TOOL RESULT]", "")
        text = re.sub(r"(?mi)^Based on the above instructions, answer the user's questions below\.?\s*$", "", text)
        # Remove common orchestration/planning meta-sentences from the visible answer.
        text = re.sub(
            r"(?im)^\s*.*(?:don't\s+see\s+any\s+specific\s+question|no\s+clear\s+question|without\s+invoking\s+any\s+tool|requires\s+the\s+use\s+of\s+google\s*trends).*$\n?",
            "",
            text,
        )
        text = re.sub(
            r"(?im)^\s*.*(?:i(?:'| a)m\s+respond(?:ing)?\s+directly\s+without\s+invoking\s+any\s+tool|i\s+will\s+respond\s+directly\s+without\s+invoking\s+any\s+tool).*$\n?",
            "",
            text,
        )
        text = re.sub(
            r"(?im)^\s*.*(?:i(?:'| a)m\s+fetching\s+the\s+latest\s+context|i(?:'| a)m\s+retrieving\s+the\s+latest\s+information|one\s+moment\s+please|please\s+wait\s+a\s+moment).*$\n?",
            "",
            text,
        )
        text = re.sub(r"(?im)^\s*\*\*(?:action|purpose|response)\*\*:\s*.*$\n?", "", text)
        text = re.sub(r"(?im)^\s*let\s+me\s+fetch\s+the\s+current\s+trending\s+topics.*$\n?", "", text)
        text = re.sub(r"(?im)^\s*invoking\s+the\s+\"?google\s+trends\"?\s+tool.*$\n?", "", text)
        text = re.sub(r"(?im)^\s*\|\s*\{[^}]+\}\s*\|\s*why\s+is\s+it\s+trending\??\s*$", "", text)
        # Remove raw markdown image artifacts from model output; UI renders images from markers.
        text = re.sub(r"!\[[^\]]*\]\((?:data:image[^)]*|[^)]*)\)", "", text)
        # Remove raw tool result JSON blobs from main chat.
        if '"tool"' in text and '"result"' in text and text.strip().startswith('['):
            text = ""
        text = text.strip()
        latest_tool_results = self._extract_latest_tool_results(history)
        generated_url = None
        generated_id = None
        analysis = None
        notes = None
        if latest_tool_results:
            first = latest_tool_results[0] if isinstance(latest_tool_results[0], dict) else {}
            result = first.get("result", {}) if isinstance(first, dict) else {}
            if isinstance(result, dict):
                if isinstance(result.get("generated_image_url"), str):
                    generated_url = result.get("generated_image_url")
                if isinstance(result.get("generated_image_id"), str):
                    generated_id = result.get("generated_image_id")
                if isinstance(result.get("analysis"), str):
                    analysis = result.get("analysis")
                if isinstance(result.get("notes"), str):
                    notes = result.get("notes")
        if isinstance(analysis, str) and analysis.strip():
            if re.search(r"(?i)\bfailed\b|model returned no image output|pending", text):
                text = analysis.strip()
        if (not text) and isinstance(analysis, str) and analysis.strip():
            text = analysis.strip()
        if (not text) and isinstance(notes, str) and notes.strip():
            text = notes.strip()
        if generated_url and "[IMAGE_URL:" not in text:
            marker_lines = []
            if generated_id:
                marker_lines.append(f"[IMAGE_ID:{generated_id}]")
            marker_lines.append(f"[IMAGE_URL:{generated_url}]")
            text = (text + "\n\n" + "\n".join(marker_lines)).strip() if text else "\n".join(marker_lines)
        if text:
            return text
        return self._build_fallback_answer_from_tool_result(history)

    def _normalize_messages(self, messages: List[BaseMessage]) -> list[BaseMessage]:
        """Ensure all incoming messages are valid LangChain BaseMessage objects."""
        clean_messages: list[BaseMessage] = []
        for msg in messages:
            if isinstance(msg, BaseMessage):
                clean_messages.append(msg)
                continue
            if isinstance(msg, dict):
                role = msg.get("type", msg.get("role", "user"))
                content = msg.get("content", "")
                if role in ("user", "human"):
                    clean_messages.append(HumanMessage(content=content))
                elif role in ("assistant", "ai"):
                    clean_messages.append(AIMessage(content=content))
                elif role == "system":
                    clean_messages.append(SystemMessage(content=content))
        return clean_messages

    def _is_tool_call_only_assistant_text(self, text: str) -> bool:
        """True if content is empty or only [TOOL_CALL:...] lines (no user-facing prose)."""
        flat = self._flatten_message_content(text).strip()
        if not flat:
            return True
        for line in flat.splitlines():
            ln = line.strip()
            if not ln:
                continue
            if "[TOOL_CALL:" not in ln or not TOOL_CALL_PATTERN.search(ln):
                return False
        return True

    def _pick_visible_assistant_reply(
        self,
        final_msg: AIMessage,
        planner_content: str,
        branch: list[BaseMessage],
    ) -> AIMessage:
        """Prefer a normal final answer; otherwise tool JSON fallback, then planner text."""
        final_text = self._flatten_message_content(getattr(final_msg, "content", None)).strip()
        planner_text = self._flatten_message_content(planner_content).strip()
        tool_fb = self._build_fallback_answer_from_tool_result(branch)
        bad_tool_fb = tool_fb == "I could not generate a final answer from tool output."

        if final_text and not self._is_tool_call_only_assistant_text(final_text):
            return final_msg

        if tool_fb and not bad_tool_fb:
            return AIMessage(content=tool_fb)

        if planner_text and not self._is_tool_call_only_assistant_text(planner_text):
            return AIMessage(content=planner_text)

        return AIMessage(
            content=final_text or planner_text or (tool_fb if not bad_tool_fb else "") or "No response generated."
        )

    async def _run_agentic_loop(
        self, agent: Agent, messages: List[BaseMessage]
    ) -> tuple[AIMessage, list[BaseMessage], list[dict[str, Any]]]:
        """Planner -> optional tool -> final answer. Chat history is only in the system prompt."""
        tools = self.db.query(Tool).filter(Tool.agent_id == agent.id).all()
        full_history = self._normalize_messages(messages)
        prior_turns, latest_q = self._split_prior_and_latest_user(full_history)
        history_for_infer = list(prior_turns) + [HumanMessage(content=latest_q)]
        tool_by_name = {t.name: t for t in tools}
        branch: list[BaseMessage] = []
        trace_steps: list[dict[str, Any]] = []

        max_tok = int(getattr(settings, "CHAT_HISTORY_MAX_TOKENS", 8000) or 8000)
        history_text_display = self._trim_history_by_tokens(
            self._format_turns_as_history_text(prior_turns), max_tok
        ) or "(No prior messages.)"

        sys_planner = self._build_runtime_system_prompt(
            agent, tools, prior_turns, latest_q, branch, allow_tool_calls=True
        )
        planner_msg = await self._invoke_with_system_prompt(agent, sys_planner, branch)
        branch.append(planner_msg)
        planner_content = self._flatten_message_content(getattr(planner_msg, "content", None))

        trace_steps.extend(
            [
                {
                    "type": "system_prompt",
                    "content": sys_planner,
                    "label": "System prompt (planning turn)",
                },
                {
                    "type": "conversation_history",
                    "content": history_text_display,
                    "label": "Conversation history",
                },
                {"type": "user_question", "content": latest_q, "label": "User question"},
                {"type": "agent_thinking", "content": planner_content, "label": "Agent thinking"},
            ]
        )

        first_tool_call = self._extract_first_tool_call(planner_content)
        if not first_tool_call:
            first_tool_call = self._auto_select_tool_call(tools, history_for_infer)

        if not first_tool_call:
            sys_final = self._build_runtime_system_prompt(
                agent, tools, prior_turns, latest_q, branch, allow_tool_calls=False
            )
            trace_steps.append(
                {
                    "type": "system_prompt",
                    "content": sys_final,
                    "label": "System prompt (final turn)",
                }
            )
            final_msg = await self._invoke_with_system_prompt(agent, sys_final, branch)
            final_msg = self._pick_visible_assistant_reply(final_msg, planner_content, branch)
            branch.append(final_msg)
            final_raw = self._flatten_message_content(getattr(final_msg, "content", None))
            trace_steps.append(
                {"type": "final_response", "content": final_raw, "label": "Final response"}
            )
            return final_msg, history_for_infer + branch, trace_steps

        tool_name, params = first_tool_call
        tool = _resolve_attached_tool(tool_by_name, tool_name)
        tool_key = (tool.implementation or tool.name) if tool else tool_name
        params = self._infer_missing_tool_params(
            tool_name, params, history_for_infer, tool_implementation=tool_key
        )
        trace_steps.append(
            {
                "type": "tool_call",
                "content": f"Tool: {tool_name}\nParameters:\n{json.dumps(params, indent=2)}",
                "label": "Tool call",
                "metadata": {"tool": tool_name, "parameters": params},
            }
        )
        if tool:
            result = ToolExecutor.execute(tool, params)
            tool_payload = [{"tool": tool_name, "result": result}]
        else:
            known = ", ".join(repr(n) for n in tool_by_name.keys()) or "(none — connect tools in Create Agent)"
            tool_payload = [
                {
                    "tool": tool_name,
                    "error": f"Unknown tool: {tool_name}. Attached tools for this agent (exact names): {known}",
                }
            ]

        tool_result_body = (
            f"[TOOL RESULT]\n{json.dumps(tool_payload, indent=2)}\n\n"
            "Use the above tool result to answer the user."
        )
        branch.append(SystemMessage(content=tool_result_body))
        trace_steps.append(
            {
                "type": "tool_result",
                "content": json.dumps(tool_payload, indent=2),
                "label": "Tool result (JSON)",
            }
        )

        sys_final = self._build_runtime_system_prompt(
            agent, tools, prior_turns, latest_q, branch, allow_tool_calls=False
        )
        trace_steps.append(
            {
                "type": "system_prompt",
                "content": sys_final,
                "label": "System prompt (final turn)",
            }
        )
        final_msg = await self._invoke_with_system_prompt(agent, sys_final, branch)
        final_msg = self._pick_visible_assistant_reply(final_msg, planner_content, branch)
        branch.append(final_msg)
        trace_steps.append(
            {
                "type": "final_response",
                "content": self._flatten_message_content(getattr(final_msg, "content", None)),
                "label": "Final response",
            }
        )
        return final_msg, history_for_infer + branch, trace_steps
    
    def _tools_node(self, tools: List[Tool]):
        """Tools node that executes built-in tools."""
        tool_by_name = {t.name: t for t in tools}

        async def node(state: Dict[str, Any]) -> Dict[str, Any]:
            messages = state.get("messages", []) or []
            last_msg = messages[-1] if messages else None
            if not last_msg or not hasattr(last_msg, "content"):
                return {"messages": []}

            content = last_msg.content or ""
            matches = TOOL_CALL_PATTERN.findall(content)
            results = []
            for match in matches:
                tool_name = match[0].strip()
                params_str = match[1].strip() if len(match) > 1 and match[1] else ""
                params = {}
                if params_str:
                    try:
                        params = json.loads(params_str)
                    except json.JSONDecodeError:
                        pass
                tool = _resolve_attached_tool(tool_by_name, tool_name)
                if tool:
                    result = ToolExecutor.execute(tool, params)
                    results.append({"tool": tool_name, "result": result})
                else:
                    known = ", ".join(repr(n) for n in tool_by_name.keys()) or "(none attached)"
                    results.append(
                        {
                            "tool": tool_name,
                            "error": f"Unknown tool: {tool_name}. Attached tools for this agent (use exact name): {known}",
                        }
                    )
            # Inject tool result as a message so agent can use it
            result_content = json.dumps(results, indent=2)
            tool_result_msg = SystemMessage(
                content=f"[TOOL RESULT]\n{result_content}\n\nUse the above tool result to answer the user."
            )
            return {"messages": [tool_result_msg]}
        return node
    
    def _should_use_tools(self, state: Dict[str, Any]) -> str:
        """Determine if tools should be used based on [TOOL_CALL:...] in last AIMessage."""
        messages = state.get("messages", []) or []
        if not messages:
            return "end"
        last_msg = messages[-1]
        if not isinstance(last_msg, AIMessage):
            return "end"
        content = getattr(last_msg, "content", None) or ""
        if TOOL_CALL_PATTERN.search(content):
            return "tools"
        return "end"
    
    async def execute(
        self,
        agent: Agent,
        messages: List[BaseMessage],
        stream: bool = False
    ) -> AsyncIterator[str]:
        """Execute agent with given messages."""
        try:
            final_msg, hist, _trace = await self._run_agentic_loop(agent, messages)
            response = str(getattr(final_msg, "content", "") or "")
            response = self._sanitize_user_visible_response(response, hist)
            if stream and len(response) > 100:
                for i in range(0, len(response), 50):
                    yield response[i:i + 50]
            else:
                yield response
        except Exception as e:
            import traceback
            error_str = f"Error: {str(e)}"
            print(f"Execution error: {error_str}\n{traceback.format_exc()}")
            yield error_str
    
    async def execute_async(
        self,
        agent: Agent,
        messages: List[BaseMessage],
        include_trace: bool = False,
    ) -> tuple[str, list[dict[str, Any]] | None]:
        """Execute agent with given messages. Returns (response, trace or None)."""
        response = ""
        trace_steps: list[dict[str, Any]] | None = [] if include_trace else None

        try:
            final_msg, hist, built_trace = await self._run_agentic_loop(agent, messages)
            response = str(getattr(final_msg, "content", "") or "")
            response = self._sanitize_user_visible_response(response, hist)
            if include_trace:
                trace_steps = built_trace
        except Exception as e:
            import traceback
            error_str = f"Error: {str(e)}"
            print(f"Execution error: {error_str}\n{traceback.format_exc()}")
            response = f"I apologize, but I encountered an error: {error_str}"
            if trace_steps is not None:
                trace_steps = [
                    {
                        "type": "final_response",
                        "content": error_str,
                        "label": "Error",
                    }
                ]

        return response, trace_steps
