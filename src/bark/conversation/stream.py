"""Shared agent streaming loop for Telegram and CLI."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

from pydantic_ai import Agent, AgentRunResultEvent
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
)
from pydantic_ai.usage import UsageLimits

from bark.agent.deps import AgentDeps
from bark.agent.limits import usage_limit_reply, usage_limits_for_settings
from bark.conversation.constants import TOOL_STATUS
from bark.conversation.llm_debug import TurnLlmDebugTracker, record_llm_run_debug
from bark.conversation.timing import TurnTimer
from bark.conversation.tokens import TurnTokenTracker, record_llm_run_usage
from bark.tools.types import InlineKeyboardLayout, SendFile

OnStatus = Callable[[str], Awaitable[None]]
OnText = Callable[[str], Awaitable[None]]

# When a new TextPart starts after a tool, pydantic-ai separates segments (see
# AgentStream._stream_text_deltas_ungrouped); mirror that for display/history.
_TEXT_AFTER_TOOL_KINDS = frozenset(
    {"tool-call", "builtin-tool-call", "builtin-tool-return"}
)


async def stream_agent_turn(
    agent: Agent[AgentDeps, str],
    deps: AgentDeps,
    user_prompt: str,
    *,
    message_history: list | None = None,
    usage_limits: UsageLimits | None = None,
    on_status: OnStatus | None = None,
    on_text: OnText | None = None,
    timer: TurnTimer | None = None,
    token_tracker: TurnTokenTracker | None = None,
    llm_debug_tracker: TurnLlmDebugTracker | None = None,
    model_name: str = "",
    cancel_event: asyncio.Event | None = None,
) -> tuple[str, list[SendFile], InlineKeyboardLayout | None]:
    """Run the agent with streaming events and optional surface callbacks.

    When ``timer`` is given, the run is split into disjoint segments: time
    spent waiting on/streaming from the model ("agent: llm") and time spent
    executing each tool ("agent: tool <name>").
    """
    accumulated = ""

    async def _emit_status(tool_name: str) -> None:
        if on_status is None:
            return
        status = TOOL_STATUS.get(tool_name, f"⚙️ {tool_name}…")
        await on_status(status)

    async def _emit_text(text: str) -> None:
        if on_text is None:
            return
        await on_text(text)

    phase = "agent: llm"
    last_tick = time.perf_counter()

    def _tick(next_phase: str | None = None) -> None:
        """Attribute wall time since the last event to the current phase."""
        nonlocal phase, last_tick
        if timer is None:
            return
        now = time.perf_counter()
        timer.record(phase, now - last_tick)
        last_tick = now
        if next_phase is not None:
            phase = next_phase

    limits = usage_limits or usage_limits_for_settings(deps.settings)

    try:
        async with agent.run_stream_events(
            user_prompt,
            deps=deps,
            message_history=message_history or [],
            usage_limits=limits,
        ) as stream:
            async for event in stream:
                if cancel_event is not None and cancel_event.is_set():
                    break
                if isinstance(event, FunctionToolCallEvent):
                    _tick(f"agent: tool {event.part.tool_name}")
                elif isinstance(event, FunctionToolResultEvent):
                    _tick("agent: llm")
                elif isinstance(event, PartStartEvent):
                    _tick()
                    tool_name = getattr(event.part, "tool_name", None)
                    if tool_name:
                        await _emit_status(tool_name)
                    elif isinstance(event.part, TextPart) and event.part.content:
                        if accumulated and event.previous_part_kind in _TEXT_AFTER_TOOL_KINDS:
                            accumulated += "\n\n"
                        accumulated += event.part.content
                        await _emit_text(accumulated)
                elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                    _tick()
                    accumulated += event.delta.content_delta
                    await _emit_text(accumulated)
                elif isinstance(event, AgentRunResultEvent):
                    _tick()
                    if token_tracker is not None:
                        record_llm_run_usage(
                            token_tracker,
                            event.result,
                            default_model=model_name,
                        )
                    if llm_debug_tracker is not None:
                        record_llm_run_debug(llm_debug_tracker, event.result)
                    if event.result.output and not accumulated.strip():
                        accumulated = str(event.result.output)
    except UsageLimitExceeded as exc:
        accumulated = usage_limit_reply(exc, accumulated)
        await _emit_text(accumulated)
    _tick()

    pending_files: list[SendFile] = list(deps.pending_files)
    pending_keyboard = deps.pending_keyboard
    final_text = accumulated.strip() or "Done."
    return final_text, pending_files, pending_keyboard
