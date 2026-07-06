"""Shared agent turn pipeline for Telegram and CLI."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager, nullcontext
from typing import Any, Literal

from aiogram import Bot
from pydantic_ai import Agent
from pydantic_ai.usage import UsageLimits
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.agent.core import create_agent
from bark.agent.deps import AgentDeps, StageArtifact, Surface
from bark.agent.limits import usage_limits_for_settings
from bark.approval.protocol import ApprovalManagerProtocol
from bark.artifacts.store import list_thread_artifacts
from bark.config import Settings
from bark.conversation.llm_debug import TurnLlmDebugTracker
from bark.conversation.stream import stream_agent_turn
from bark.conversation.timing import TurnTimer
from bark.conversation.tokens import (
    TurnTokenTracker,
    emit_turn_token_log,
    record_prompt_breakdown,
)
from bark.db.models import Chat, Message
from bark.mcp import load_mcp_toolsets_from_settings
from bark.memory.compaction import get_relevant_session_summary
from bark.memory.fts import search_memories
from bark.memory.store import (
    build_message_history,
    count_tokens,
    detect_topic_shift,
    get_or_create_chat,
    maybe_rotate_for_topic_shift,
    maybe_rotate_idle_session,
    save_message,
)
from bark.tools.types import SendFile

DeliverFiles = Callable[[list[SendFile]], Awaitable[None]]

StreamFn = Callable[..., Awaitable[tuple[str, list[SendFile]]]]

RotationPolicy = Literal["auto", "idle_only", "manual", "suggest"]


def infer_surface(chat_id: int | str | None, surface: Surface | None = None) -> Surface:
    if surface is not None:
        return surface
    if isinstance(chat_id, str):
        return "web"
    return "telegram"


def _step(timer: TurnTimer | None, name: str) -> AbstractContextManager[None]:
    return timer.step(name) if timer is not None else nullcontext()


async def _apply_rotation_policy(
    db: AsyncSession,
    settings: Settings,
    chat: Chat,
    user_text: str,
    rotation_policy: RotationPolicy,
) -> tuple[Chat, str | None]:
    """Apply session rotation rules; return updated chat and optional suggestion."""
    suggestion: str | None = None

    if rotation_policy in ("auto", "idle_only", "suggest"):
        chat = await maybe_rotate_idle_session(db, settings, chat)

    if rotation_policy == "auto":
        chat = await maybe_rotate_for_topic_shift(db, settings, chat, user_text)
    elif rotation_policy == "suggest":
        suggestion = await detect_topic_shift(db, settings, chat, user_text)

    return chat, suggestion


async def prepare_agent_turn(
    db: AsyncSession,
    settings: Settings,
    chat_id: int | str,
    chat_kind: str,
    user_text: str,
    approval_manager: ApprovalManagerProtocol,
    *,
    bot: Bot | None = None,
    timer: TurnTimer | None = None,
    token_tracker: TurnTokenTracker | None = None,
    rotation_policy: RotationPolicy = "auto",
    surface: Surface | None = None,
    edit_of_message_id: str | None = None,
) -> tuple[AgentDeps, Agent[AgentDeps, str], list, str, Chat, str | None, str | None]:
    with _step(timer, "load chat"):
        chat = await get_or_create_chat(db, chat_id, chat_kind)

    edit_parent_id: str | None = None
    history_leaf_id: str | None = None
    if edit_of_message_id:
        result = await db.execute(
            select(Message).where(
                Message.id == edit_of_message_id,
                Message.chat_id == chat.id,
                Message.thread_id == chat.thread_id,
            )
        )
        edited = result.scalar_one_or_none()
        if edited is None or edited.role != "user":
            raise ValueError("Edit target must be a user message in the current thread")
        edit_parent_id = edited.parent_id
        history_leaf_id = edited.parent_id
        rotation_policy = "manual"

    with _step(timer, "session check"):
        chat, rotation_suggestion = await _apply_rotation_policy(
            db, settings, chat, user_text, rotation_policy
        )
    session_summary = await get_relevant_session_summary(db, settings, chat.id, user_text)
    resolved_surface = infer_surface(chat_id, surface)
    thread_artifacts: list[dict] = []
    if resolved_surface == "web":
        for artifact in await list_thread_artifacts(db, chat.id, chat.thread_id):
            thread_artifacts.append(
                {
                    "id": artifact.id,
                    "title": artifact.title,
                    "kind": artifact.kind,
                    "version": artifact.version,
                    "status": artifact.status,
                    "stale": artifact.version > artifact.agent_read_version,
                }
            )
    with _step(timer, "memory search"):
        memories = await search_memories(db, settings, user_text, token_tracker=token_tracker)
    memory_texts = [m.content for m in memories]
    deps = AgentDeps(
        db=db,
        settings=settings,
        bot=bot,
        chat_id=chat_id,
        surface=resolved_surface,
        user_message=user_text,
        relevant_memories=memory_texts,
        previous_session_summary=session_summary[0] if session_summary else None,
        previous_session_ended_at=session_summary[1] if session_summary else None,
        thread_artifacts=thread_artifacts,
        approval_manager=approval_manager,
    )
    with _step(timer, "build history"):
        if edit_of_message_id and history_leaf_id is None:
            history = []
        else:
            history = await build_message_history(
                db,
                settings,
                chat,
                leaf_message_id=history_leaf_id,
            )
    model_name = chat.model_override or settings.primary_model
    with _step(timer, "create agent"):
        toolsets = load_mcp_toolsets_from_settings(settings)
        agent = create_agent(settings, model_name, extra_toolsets=toolsets)
    if token_tracker is not None:
        record_prompt_breakdown(
            token_tracker,
            settings,
            relevant_memories=memory_texts,
            history=history,
            user_text=user_text,
            session_summary=session_summary[0] if session_summary else None,
            agent=agent,
        )
    return deps, agent, history, model_name, chat, rotation_suggestion, edit_parent_id


async def handle_agent_turn(
    db: AsyncSession,
    settings: Settings,
    chat_id: int | str,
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
    llm_debug_tracker: TurnLlmDebugTracker | None = None,
    stream_fn: StreamFn | None = None,
    stream_fn_kwargs: dict[str, Any] | None = None,
    after_prepare: Callable[[Chat], dict[str, Any]] | None = None,
    rotation_policy: RotationPolicy = "auto",
    surface: Surface | None = None,
    on_rotation_suggest: Callable[[str], Awaitable[None]] | None = None,
    on_artifacts: Callable[[list[StageArtifact]], Awaitable[None]] | None = None,
    cancel_event: asyncio.Event | None = None,
    edit_of_message_id: str | None = None,
    on_user_message_saved: Callable[[str], Awaitable[None]] | None = None,
) -> tuple[str, list[SendFile], str | None]:
    """Persist user message, run agent stream, persist assistant reply, deliver files."""
    deps, agent, history, model_name, chat, rotation_suggestion, edit_parent_id = (
        await prepare_agent_turn(
            db,
            settings,
            chat_id,
            chat_kind,
            user_text,
            approval_manager,
            bot=bot,
            timer=timer,
            token_tracker=token_tracker,
            rotation_policy=rotation_policy,
            surface=surface,
            edit_of_message_id=edit_of_message_id,
        )
    )
    if rotation_suggestion and on_rotation_suggest is not None:
        await on_rotation_suggest(rotation_suggestion)

    with _step(timer, "save user message"):
        if edit_of_message_id is not None:
            user_msg = await save_message(
                db,
                chat,
                "user",
                user_text,
                parent_id=edit_parent_id,
            )
        else:
            user_msg = await save_message(db, chat, "user", user_text)
        if on_user_message_saved is not None:
            await on_user_message_saved(user_msg.id)

    limits = usage_limits or usage_limits_for_settings(settings)
    extra = dict(stream_fn_kwargs or {})
    if after_prepare is not None:
        extra.update(after_prepare(chat))
    if stream_fn is not None:
        final_text, files = await stream_fn(
            agent=agent,
            deps=deps,
            user_text=user_text,
            history=history,
            usage_limits=limits,
            on_status=on_status,
            on_text=on_text,
            timer=timer,
            token_tracker=token_tracker,
            model_name=model_name,
            llm_debug_tracker=llm_debug_tracker,
            **extra,
        )
    else:
        final_text, files, _keyboard = await stream_agent_turn(
            agent,
            deps,
            user_text,
            message_history=history,
            usage_limits=limits,
            on_status=on_status,
            on_text=on_text,
            timer=timer,
            token_tracker=token_tracker,
            llm_debug_tracker=llm_debug_tracker,
            model_name=model_name,
            cancel_event=cancel_event,
        )

    if token_tracker is not None:
        token_tracker.record_estimate(
            "reply: assistant",
            count_tokens(final_text),
            "assistant output text",
        )
    with _step(timer, "save assistant message"):
        assistant_msg = await save_message(db, chat, "assistant", final_text)
        if llm_debug_tracker is not None and llm_debug_tracker.has_data():
            meta = dict(assistant_msg.web_meta or {})
            meta["llm_debug"] = llm_debug_tracker.to_api()
            assistant_msg.web_meta = meta
            await db.commit()
            await db.refresh(assistant_msg)

    from bark.memory.thread_naming import schedule_thread_naming

    schedule_thread_naming(settings, chat.id, chat.thread_id)

    if files and deliver_files is not None:
        with _step(timer, "deliver files"):
            await deliver_files(files)
    if deps.pending_artifacts and on_artifacts is not None:
        await on_artifacts(deps.pending_artifacts)

    emit_turn_token_log(
        settings,
        chat_id=chat_id,
        model_name=model_name,
        tracker=token_tracker,
    )
    return final_text, files, rotation_suggestion
