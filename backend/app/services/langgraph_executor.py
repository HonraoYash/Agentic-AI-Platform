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

You have access to these tools:
{tool_descs}

To invoke a tool, output exactly on its own line: [TOOL_CALL:ToolName]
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

    def _extract_latest_tool_results(self, messages: list[BaseMessage]) -> list[dict[str, Any]] | None:
        """Extract JSON payload from the latest [TOOL RESULT] system message."""
        for msg in reversed(messages):
            if not isinstance(msg, SystemMessage):
                continue
            content = getattr(msg, "content", "") or ""
            if not isinstance(content, str) or "[TOOL RESULT]" not in content:
                continue
            json_text = content.split("[TOOL RESULT]", 1)[1].strip()
            if "\n\nUse the above tool result to answer the user." in json_text:
                json_text = json_text.split("\n\nUse the above tool result to answer the user.", 1)[0].strip()
            try:
                parsed = json.loads(json_text)
                if isinstance(parsed, list):
                    return parsed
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

    def _build_runtime_system_prompt(
        self,
        agent: Agent,
        tools: List[Tool],
        history: list[BaseMessage],
        allow_tool_calls: bool,
    ) -> str:
        """Build runtime system prompt for planning or final-answer phase."""
        latest_user_question = self._get_latest_user_question(history)
        grounding_instruction = ""
        latest_tool_results = self._extract_latest_tool_results(history)
        if latest_tool_results is not None:
            grounding_instruction = self._build_tool_grounding_instruction(latest_tool_results)

        tools_instruction = ""
        if allow_tool_calls and tools:
            tool_descs = "\n".join(f"- {t.name}: {t.description}" for t in tools)
            tools_instruction = f"""

You have access to these tools:
{tool_descs}

If tool data is needed, emit exactly: [TOOL_CALL:ToolName] (optional params JSON).
When emitting a tool call, output ONLY tool-call line(s).
If a tool needs parameters, include inline JSON on the same line:
[TOOL_CALL:ToolName] | {{"key":"value"}}
For Trend Context Search, ALWAYS provide query, e.g.:
[TOOL_CALL:Trend Context Search] | {{"query":"baseball"}}
For Nano Banana, ALWAYS provide prompt.
If user uploaded an image, also include image_id from [IMAGE_ID:...] markers in history."""
        else:
            tools_instruction = """

Do NOT call any tools in this turn.
Return only the final user-facing answer based on conversation context and latest [TOOL RESULT] if available.
If any earlier instruction conflicts with the user's latest question, prioritize answering the latest question exactly.
Do NOT explain tool decisions, planning steps, or internal reasoning.
Do NOT mention whether you invoked or skipped a tool unless the user explicitly asked about tools/traces."""

        return f"""{agent.system_prompt}
{tools_instruction}
{grounding_instruction}

Latest user question (highest priority to answer exactly):
{latest_user_question}
"""

    async def _invoke_agent_message(
        self,
        agent: Agent,
        history: list[BaseMessage],
        tools: List[Tool],
        allow_tool_calls: bool,
    ) -> AIMessage:
        """Invoke model with current history and runtime system prompt."""
        temperature = float(agent.temperature)
        system_prompt = self._build_runtime_system_prompt(agent, tools, history, allow_tool_calls)
        prompt_messages: list[BaseMessage] = [SystemMessage(content=system_prompt)] + history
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

    async def _run_agentic_loop(self, agent: Agent, messages: List[BaseMessage]) -> list[BaseMessage]:
        """Run strict classical flow: ask LLM -> optional one tool call -> final LLM answer."""
        tools = self.db.query(Tool).filter(Tool.agent_id == agent.id).all()
        history = self._normalize_messages(messages)
        tool_by_name = {t.name: t for t in tools}

        # Phase 1: planner turn (tool call allowed)
        planner_msg = await self._invoke_agent_message(agent, history, tools, allow_tool_calls=True)
        history.append(planner_msg)
        planner_content = getattr(planner_msg, "content", "") or ""

        first_tool_call = self._extract_first_tool_call(planner_content if isinstance(planner_content, str) else "")
        if not first_tool_call:
            first_tool_call = self._auto_select_tool_call(tools, history)
            if not first_tool_call:
                final_msg = await self._invoke_agent_message(agent, history, [], allow_tool_calls=False)
                history.append(final_msg)
                return history

        tool_name, params = first_tool_call
        tool = tool_by_name.get(tool_name)
        tool_key = (tool.implementation or tool.name) if tool else tool_name
        params = self._infer_missing_tool_params(tool_name, params, history, tool_implementation=tool_key)
        if tool:
            result = ToolExecutor.execute(tool, params)
            tool_payload = [{"tool": tool_name, "result": result}]
        else:
            tool_payload = [{"tool": tool_name, "error": f"Unknown tool: {tool_name}"}]

        history.append(
            SystemMessage(
                content=f"[TOOL RESULT]\n{json.dumps(tool_payload, indent=2)}\n\nUse the above tool result to answer the user."
            )
        )

        # Phase 2: final answer turn (tool calls disallowed)
        final_msg = await self._invoke_agent_message(agent, history, [], allow_tool_calls=False)
        final_content = getattr(final_msg, "content", "") or ""
        if isinstance(final_content, str) and TOOL_CALL_PATTERN.search(final_content):
            final_msg = AIMessage(content=self._build_fallback_answer_from_tool_result(history))
        elif not isinstance(final_content, str) or not final_content.strip():
            final_msg = AIMessage(content=self._build_fallback_answer_from_tool_result(history))
        history.append(final_msg)

        return history
    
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
                tool = tool_by_name.get(tool_name)
                if tool:
                    result = ToolExecutor.execute(tool, params)
                    results.append({"tool": tool_name, "result": result})
                else:
                    results.append({"tool": tool_name, "error": f"Unknown tool: {tool_name}"})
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
            all_messages = await self._run_agentic_loop(agent, messages)
            response, _ = self._build_trace_and_response(all_messages)
            response = self._sanitize_user_visible_response(response, all_messages)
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
            all_messages = await self._run_agentic_loop(agent, messages)
            response, built_trace = self._build_trace_and_response(all_messages)
            response = self._sanitize_user_visible_response(response, all_messages)
            if include_trace:
                trace_steps = built_trace
        except Exception as e:
            import traceback
            error_str = f"Error: {str(e)}"
            print(f"Execution error: {error_str}\n{traceback.format_exc()}")
            response = f"I apologize, but I encountered an error: {error_str}"
            trace_steps = trace_steps or []

        return response, trace_steps

    def _build_trace_and_response(self, all_messages: list) -> tuple[str, list[dict[str, Any]]]:
        """Build trace steps from messages and extract final response."""
        trace_steps: list[dict[str, Any]] = []
        final_response = ""

        for msg in all_messages:
            content = ""
            if isinstance(msg, dict):
                content = msg.get("content", "") or ""
            elif hasattr(msg, "content"):
                content = getattr(msg, "content", "") or ""
            content = str(content) if content else ""

            if not content.strip():
                continue

            if isinstance(msg, HumanMessage) or (isinstance(msg, dict) and msg.get("type") == "human"):
                trace_steps.append({"type": "user_input", "content": content, "label": "User Input"})
            elif isinstance(msg, AIMessage) or (isinstance(msg, dict) and msg.get("type") == "ai"):
                if "[TOOL_CALL:" in content:
                    trace_steps.append({"type": "tool_call", "content": content, "label": "Tool Call"})
                else:
                    trace_steps.append({"type": "agent_response", "content": content, "label": "Agent Response"})
                    final_response = content
            elif isinstance(msg, SystemMessage) or (isinstance(msg, dict) and msg.get("type") == "system"):
                if "[TOOL RESULT]" in content:
                    trace_steps.append({"type": "tool_result", "content": content, "label": "Tool Result"})

        return final_response or "No response generated", trace_steps
