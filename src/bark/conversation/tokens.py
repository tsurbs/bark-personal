"""Token usage tracking for a single agent turn (CLI debug mode)."""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.usage import RunUsage

from bark.agent.prompts import build_persona
from bark.config import Settings
from bark.memory.store import count_tokens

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
) -> None:
    """Record tiktoken estimates for each prompt component."""
    from datetime import UTC, datetime

    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    tracker.record_estimate(
        "prompt: persona",
        count_tokens(build_persona(settings)),
        "system instructions",
    )
    tracker.record_estimate(
        "prompt: time",
        count_tokens(f"Current time: {now}"),
        "dynamic instructions",
    )
    if relevant_memories:
        memory_tokens = sum(count_tokens(memory) for memory in relevant_memories)
        tracker.record_estimate(
            f"prompt: memories ({len(relevant_memories)})",
            memory_tokens,
            "vector search → system prompt",
        )
    if history:
        history_tokens = sum(model_message_tokens(message) for message in history)
        tracker.record_estimate(
            f"prompt: history ({len(history)} msgs)",
            history_tokens,
            "conversation DB → message history",
        )
    tracker.record_estimate("prompt: user message", count_tokens(user_text), "current turn input")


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
