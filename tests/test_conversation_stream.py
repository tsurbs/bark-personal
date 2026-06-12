"""Tests for the shared agent streaming loop."""

from __future__ import annotations

from contextlib import asynccontextmanager
from unittest.mock import MagicMock

import pytest
from pydantic_ai.messages import PartDeltaEvent, PartStartEvent, TextPart, TextPartDelta
from pydantic_ai.run import AgentRunResult, AgentRunResultEvent

from bark.conversation.stream import stream_agent_turn


def _run_result(output: str) -> AgentRunResult[str]:
    return AgentRunResult(output=output)


@asynccontextmanager
async def _fake_stream(events):
    async def _iter():
        for event in events:
            yield event

    yield _iter()


@pytest.mark.asyncio
async def test_part_start_text_content_is_included(monkeypatch):
    """First text chunk arrives on PartStartEvent, not only on PartDeltaEvent."""
    events = [
        PartStartEvent(index=0, part=TextPart(content="Albert Einstein was ")),
        PartDeltaEvent(index=0, delta=TextPartDelta(content_delta="a physicist.")),
        AgentRunResultEvent(result=_run_result("Albert Einstein was a physicist.")),
    ]

    @asynccontextmanager
    async def run_stream_events(*_args, **_kwargs):
        async def _iter():
            for event in events:
                yield event

        yield _iter()

    agent = MagicMock()
    agent.run_stream_events = run_stream_events
    deps = MagicMock()
    deps.settings = MagicMock()
    deps.pending_files = []
    deps.pending_keyboard = None

    final_text, files, keyboard = await stream_agent_turn(
        agent,
        deps,
        "Who was Albert Einstein?",
    )

    assert final_text == "Albert Einstein was a physicist."
    assert files == []
    assert keyboard is None


@pytest.mark.asyncio
async def test_text_after_tool_inserts_paragraph_break(monkeypatch):
    events = [
        PartStartEvent(index=0, part=TextPart(content="Let me check.")),
        PartStartEvent(
            index=2,
            part=TextPart(content="Here is the answer."),
            previous_part_kind="tool-call",
        ),
        AgentRunResultEvent(result=_run_result("ignored")),
    ]

    @asynccontextmanager
    async def run_stream_events(*_args, **_kwargs):
        async def _iter():
            for event in events:
                yield event

        yield _iter()

    agent = MagicMock()
    agent.run_stream_events = run_stream_events
    deps = MagicMock()
    deps.settings = MagicMock()
    deps.pending_files = []
    deps.pending_keyboard = None

    final_text, _, _ = await stream_agent_turn(agent, deps, "hi")

    assert final_text == "Let me check.\n\nHere is the answer."
