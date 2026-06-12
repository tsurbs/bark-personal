"""Shared agent turn pipeline for Telegram and CLI."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager, nullcontext

from aiogram import Bot
from pydantic_ai import Agent
from pydantic_ai.usage import UsageLimits
from sqlalchemy.ext.asyncio import AsyncSession

from bark.agent.core import create_agent
from bark.agent.deps import AgentDeps
from bark.agent.limits import usage_limits_for_settings
from bark.approval.protocol import ApprovalManagerProtocol
from bark.config import Settings
from bark.conversation.stream import stream_agent_turn
from bark.conversation.timing import TurnTimer
from bark.conversation.tokens import TurnTokenTracker, record_prompt_breakdown
from bark.db.models import Chat
from bark.mcp import load_mcp_toolsets_from_settings
from bark.memory.compaction import get_relevant_session_summary
from bark.memory.fts import search_memories
from bark.memory.store import (
    build_message_history,
    count_tokens,
    get_or_create_chat,
    maybe_rotate_for_topic_shift,
    maybe_rotate_idle_session,
    save_message,
)
from bark.tools.types import SendFile

DeliverFiles = Callable[[list[SendFile]], Awaitable[None]]


def _step(timer: TurnTimer | None, name: str) -> AbstractContextManager[None]:
    return timer.step(name) if timer is not None else nullcontext()


async def prepare_agent_turn(
    db: AsyncSession,
    settings: Settings,
    chat_id: int,
    chat_kind: str,
    user_text: str,
    approval_manager: ApprovalManagerProtocol,
    *,
    bot: Bot | None = None,
    timer: TurnTimer | None = None,
    token_tracker: TurnTokenTracker | None = None,
) -> tuple[AgentDeps, Agent[AgentDeps, str], list, str, Chat]:
    with _step(timer, "load chat"):
        chat = await get_or_create_chat(db, chat_id, chat_kind)
    with _step(timer, "session check"):
        chat = await maybe_rotate_idle_session(db, settings, chat)
        chat = await maybe_rotate_for_topic_shift(db, settings, chat, user_text)
    session_summary = await get_relevant_session_summary(db, settings, chat_id, user_text)
    with _step(timer, "memory search"):
        memories = await search_memories(db, settings, user_text, token_tracker=token_tracker)
    memory_texts = [m.content for m in memories]
    deps = AgentDeps(
        db=db,
        settings=settings,
        bot=bot,
        chat_id=chat_id,
        user_message=user_text,
        relevant_memories=memory_texts,
        previous_session_summary=session_summary[0] if session_summary else None,
        previous_session_ended_at=session_summary[1] if session_summary else None,
        approval_manager=approval_manager,
    )
    with _step(timer, "build history"):
        history = await build_message_history(db, settings, chat)
    if token_tracker is not None:
        record_prompt_breakdown(
            token_tracker,
            settings,
            relevant_memories=memory_texts,
            history=history,
            user_text=user_text,
        )
    model_name = chat.model_override or settings.primary_model
    with _step(timer, "create agent"):
        toolsets = load_mcp_toolsets_from_settings(settings)
        agent = create_agent(settings, model_name, extra_toolsets=toolsets)
    return deps, agent, history, model_name, chat


async def handle_agent_turn(
    db: AsyncSession,
    settings: Settings,
    chat_id: int,
    chat_kind: str,
    user_text: str,
    approval_manager: ApprovalManagerProtocol,
    *,
    bot: Bot | None = None,
    on_status: Callable[[str], Awaitable[None]] | None = None,
    on_text: Callable[[str], Awaitable[None]] | None = None,
    deliver_files: DeliverFiles | None = None,
    usage_limits: UsageLimits | None = None,
    timer: TurnTimer | None = None,
    token_tracker: TurnTokenTracker | None = None,
) -> tuple[str, list[SendFile]]:
    """Persist user message, run agent stream, persist assistant reply, deliver files."""
    deps, agent, history, model_name, chat = await prepare_agent_turn(
        db,
        settings,
        chat_id,
        chat_kind,
        user_text,
        approval_manager,
        bot=bot,
        timer=timer,
        token_tracker=token_tracker,
    )
    with _step(timer, "save user message"):
        await save_message(db, chat, "user", user_text)
    final_text, files, _keyboard = await stream_agent_turn(
        agent,
        deps,
        user_text,
        message_history=history,
        usage_limits=usage_limits or usage_limits_for_settings(settings),
        on_status=on_status,
        on_text=on_text,
        timer=timer,
        token_tracker=token_tracker,
        model_name=model_name,
    )
    if token_tracker is not None:
        token_tracker.record_estimate(
            "reply: assistant",
            count_tokens(final_text),
            "assistant output text",
        )
    with _step(timer, "save assistant message"):
        await save_message(db, chat, "assistant", final_text)
    if files and deliver_files is not None:
        with _step(timer, "deliver files"):
            await deliver_files(files)
    return final_text, files
