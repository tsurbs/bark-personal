"""Token usage tracking for a single agent turn (CLI debug mode)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.usage import RunUsage

from bark.agent.prompts import build_persona
from bark.config import Settings
from bark.memory.store import count_tokens
from bark.skills.loader import format_skill_catalog, load_skills

if TYPE_CHECKING:
    from pydantic_ai import Agent

    from bark.agent.deps import AgentDeps

logger = logging.getLogger(__name__)

def should_track_turn_tokens(settings: Settings) -> bool:
    """Whether to build a per-turn prompt breakdown (CLI table and/or Logfire)."""
    return settings.debug_timing or bool(settings.logfire_token)


ESTIMATE = "estimate"
API = "api"


@dataclass
class TokenLine:
    """One row in the token breakdown."""

    step: str
    input_tokens: int = 0
    output_tokens: int = 0
    kind: str = ESTIMATE
    source: str = ""


@dataclass
class TurnTokenTracker:
    """Accumulates per-step token counts for one turn.

    Prompt-composition rows (``kind=estimate``) sum to the estimated context
    size. API rows (``kind=api``) sum to billed provider usage for the turn.
    """

    lines: list[TokenLine] = field(default_factory=list)
    tools_by_name: dict[str, int] = field(default_factory=dict)
    prompt_summary: dict[str, int] = field(default_factory=dict)

    def record_estimate(self, step: str, tokens: int, source: str) -> None:
        self.lines.append(
            TokenLine(step=step, input_tokens=tokens, kind=ESTIMATE, source=source),
        )

    def record_api(
        self,
        step: str,
        input_tokens: int,
        output_tokens: int,
        source: str,
    ) -> None:
        self.lines.append(
            TokenLine(
                step=step,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                kind=API,
                source=source,
            ),
        )

    def estimate_rows(self) -> list[TokenLine]:
        return [line for line in self.lines if line.kind == ESTIMATE]

    def api_rows(self) -> list[TokenLine]:
        return [line for line in self.lines if line.kind == API]

    @property
    def estimate_total(self) -> int:
        return sum(line.input_tokens for line in self.estimate_rows())

    @property
    def api_input_total(self) -> int:
        return sum(line.input_tokens for line in self.api_rows())

    @property
    def api_output_total(self) -> int:
        return sum(line.output_tokens for line in self.api_rows())

    @property
    def api_total(self) -> int:
        return self.api_input_total + self.api_output_total


def tool_schema_tokens(tool_def: Any) -> int:
    """Estimate tokens for one tool schema (name, description, parameters)."""
    payload = {
        "name": tool_def.name,
        "description": tool_def.description or "",
        "parameters_json_schema": tool_def.parameters_json_schema,
    }
    return count_tokens(json.dumps(payload, default=str))


def estimate_agent_tools(agent: Agent[AgentDeps, str]) -> tuple[int, dict[str, int]]:
    """Return total tool-schema tokens and per-tool counts."""
    tools = agent._function_toolset.tools
    by_name: dict[str, int] = {}
    for name, tool in tools.items():
        by_name[name] = tool_schema_tokens(tool.tool_def)
    return sum(by_name.values()), by_name


def model_message_tokens(message: ModelMessage) -> int:
    """Estimate tokens in a pydantic-ai history message."""
    if isinstance(message, ModelRequest):
        parts: list[str] = []
        for part in message.parts:
            if isinstance(part, UserPromptPart):
                parts.append(str(part.content))
            elif hasattr(part, "content") and part.content is not None:
                parts.append(str(part.content))
        return count_tokens("\n".join(parts))
    if isinstance(message, ModelResponse):
        text = message.text
        if text:
            return count_tokens(text)
        parts = [part.content for part in message.parts if isinstance(part, TextPart)]
        return count_tokens("\n".join(parts))
    return 0


def record_prompt_breakdown(
    tracker: TurnTokenTracker,
    settings: Settings,
    *,
    relevant_memories: list[str],
    history: list[ModelMessage],
    user_text: str,
    session_summary: str | None = None,
    agent: Agent[AgentDeps, str] | None = None,
) -> dict[str, int]:
    """Record tiktoken estimates for each prompt component. Returns summary counts."""
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    summary: dict[str, int] = {}

    persona_tokens = count_tokens(build_persona(settings))
    summary["persona"] = persona_tokens
    tracker.record_estimate("prompt: persona", persona_tokens, "system instructions")

    time_tokens = count_tokens(f"Current time: {now}")
    summary["time"] = time_tokens
    tracker.record_estimate("prompt: time", time_tokens, "dynamic instructions")

    if session_summary:
        session_tokens = count_tokens(session_summary)
        summary["session_summary"] = session_tokens
        tracker.record_estimate(
            "prompt: session summary",
            session_tokens,
            "past session → system prompt",
        )

    if relevant_memories:
        memory_tokens = sum(count_tokens(memory) for memory in relevant_memories)
        summary["memories"] = memory_tokens
        tracker.record_estimate(
            f"prompt: memories ({len(relevant_memories)})",
            memory_tokens,
            "FTS → system prompt",
        )

    skill_catalog = format_skill_catalog(load_skills(settings.workspace_dir))
    if skill_catalog:
        catalog_tokens = count_tokens(skill_catalog)
        summary["skill_catalog"] = catalog_tokens
        tracker.record_estimate(
            "prompt: skill catalog",
            catalog_tokens,
            "bundled + user skills → system prompt",
        )

    if agent is not None:
        tools_total, tools_by_name = estimate_agent_tools(agent)
        tracker.tools_by_name = tools_by_name
        summary["tools"] = tools_total
        tracker.record_estimate(
            f"prompt: tools ({len(tools_by_name)})",
            tools_total,
            "tool JSON schemas",
        )
        for name, tokens in sorted(tools_by_name.items(), key=lambda item: -item[1])[:5]:
            tracker.record_estimate(
                f"prompt: tool {name}",
                tokens,
                "tool schema",
            )

    if history:
        history_tokens = sum(model_message_tokens(message) for message in history)
        summary["history"] = history_tokens
        tracker.record_estimate(
            f"prompt: history ({len(history)} msgs)",
            history_tokens,
            "conversation DB → message history",
        )

    user_tokens = count_tokens(user_text)
    summary["user_message"] = user_tokens
    tracker.record_estimate("prompt: user message", user_tokens, "current turn input")

    summary["prompt_estimate"] = tracker.estimate_total
    tracker.prompt_summary = summary
    return summary


def emit_turn_token_log(
    settings: Settings,
    *,
    chat_id: int,
    model_name: str,
    tracker: TurnTokenTracker | None = None,
    prompt_summary: dict[str, int] | None = None,
) -> None:
    """Emit structured token breakdown (counts only, no message content)."""
    summary = prompt_summary or (tracker.prompt_summary if tracker else {})
    if not summary and tracker is None:
        return

    api_in = tracker.api_input_total if tracker else 0
    api_out = tracker.api_output_total if tracker else 0
    prompt_est = summary.get("prompt_estimate", tracker.estimate_total if tracker else 0)

    log_payload: dict[str, int | str] = {
        "chat_id": chat_id,
        "model": model_name,
        "prompt_estimate": prompt_est,
        "api_input": api_in,
        "api_output": api_out,
        **{key: value for key, value in summary.items() if key != "prompt_estimate"},
    }

    if settings.logfire_token:
        try:
            import logfire

            logfire.info("turn_tokens", **log_payload)
        except Exception:
            logger.debug("Logfire turn_tokens emit failed", exc_info=True)

    if settings.debug_timing:
        tools_by_name = tracker.tools_by_name if tracker else {}
        top_tools = sorted(tools_by_name.items(), key=lambda item: -item[1])[:5]
        top_str = ", ".join(f"{name}={count}" for name, count in top_tools)
        logger.info(
            "turn_tokens chat_id=%s model=%s prompt_estimate=%s persona=%s tools=%s "
            "history=%s memories=%s api_in=%s api_out=%s top_tools=[%s]",
            chat_id,
            model_name,
            prompt_est,
            summary.get("persona", 0),
            summary.get("tools", 0),
            summary.get("history", 0),
            summary.get("memories", 0),
            api_in,
            api_out,
            top_str,
        )


def _describe_model_response(response: ModelResponse) -> str:
    tool_names = [
        part.tool_name
        for part in response.parts
        if getattr(part, "tool_name", None)
    ]
    if tool_names:
        return f"tools: {', '.join(tool_names)}"
    if response.text:
        return "text reply"
    return "model response"


def record_llm_run_usage(
    tracker: TurnTokenTracker,
    result,
    *,
    default_model: str,
) -> None:
    """Record per-request and cache LLM usage from an agent run result."""
    request_idx = 0
    for message in result.new_messages():
        if not isinstance(message, ModelResponse) or not message.usage.has_values():
            continue
        request_idx += 1
        model = message.model_name or default_model
        detail = _describe_model_response(message)
        tracker.record_api(
            f"agent: llm request {request_idx}",
            message.usage.input_tokens,
            message.usage.output_tokens,
            f"{model} · {detail}",
        )

    usage: RunUsage = result.usage
    if request_idx == 0 and usage.has_values():
        tracker.record_api(
            "agent: llm (total)",
            usage.input_tokens,
            usage.output_tokens,
            default_model,
        )
    if usage.cache_read_tokens:
        tracker.record_api("agent: cache read", usage.cache_read_tokens, 0, "provider cache")
    if usage.cache_write_tokens:
        tracker.record_api("agent: cache write", usage.cache_write_tokens, 0, "provider cache")
