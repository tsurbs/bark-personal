"""Conversation history persistence and loading."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import tiktoken
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, UserPromptPart
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.db.models import Chat, Message


def _encoding():
    try:
        return tiktoken.get_encoding("cl100k_base")
    except Exception:
        return None


def count_tokens(text: str) -> int:
    enc = _encoding()
    if enc is None:
        return len(text) // 4
    return len(enc.encode(text))


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


async def get_or_create_chat(
    db: AsyncSession,
    telegram_chat_id: int,
    kind: str = "private",
) -> Chat:
    result = await db.execute(select(Chat).where(Chat.telegram_chat_id == telegram_chat_id))
    chat = result.scalar_one_or_none()
    if chat is None:
        chat = Chat(telegram_chat_id=telegram_chat_id, kind=kind)
        db.add(chat)
        await db.commit()
        await db.refresh(chat)
    return chat


async def load_messages_for_thread(db: AsyncSession, chat: Chat) -> list[Message]:
    result = await db.execute(
        select(Message)
        .where(
            Message.chat_id == chat.telegram_chat_id,
            Message.thread_id == chat.thread_id,
        )
        .order_by(Message.created_at.asc())
    )
    return list(result.scalars().all())


async def get_latest_message_in_thread(db: AsyncSession, chat: Chat) -> Message | None:
    result = await db.execute(
        select(Message)
        .where(
            Message.chat_id == chat.telegram_chat_id,
            Message.thread_id == chat.thread_id,
        )
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def rotate_thread(db: AsyncSession, settings: Settings, chat: Chat) -> Chat:
    from bark.memory.compaction import summarize_session

    old_thread_id = chat.thread_id
    messages = await load_messages_for_thread(db, chat)
    await summarize_session(db, settings, chat, messages, old_thread_id)
    chat.thread_id = str(uuid.uuid4())
    await db.commit()
    await db.refresh(chat)
    return chat


async def start_new_thread(db: AsyncSession, settings: Settings, chat: Chat) -> Chat:
    return await rotate_thread(db, settings, chat)


async def maybe_rotate_idle_session(
    db: AsyncSession,
    settings: Settings,
    chat: Chat,
) -> Chat:
    latest = await get_latest_message_in_thread(db, chat)
    if latest is None:
        return chat

    idle_cutoff = _utcnow() - timedelta(minutes=settings.session_idle_minutes)
    if latest.created_at >= idle_cutoff:
        return chat

    return await rotate_thread(db, settings, chat)


async def count_messages_in_thread(db: AsyncSession, chat: Chat) -> int:
    result = await db.execute(
        select(func.count())
        .select_from(Message)
        .where(
            Message.chat_id == chat.telegram_chat_id,
            Message.thread_id == chat.thread_id,
        )
    )
    return int(result.scalar_one())


async def get_recent_user_messages_in_thread(
    db: AsyncSession,
    chat: Chat,
    *,
    limit: int,
) -> list[Message]:
    result = await db.execute(
        select(Message)
        .where(
            Message.chat_id == chat.telegram_chat_id,
            Message.thread_id == chat.thread_id,
            Message.role == "user",
        )
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def maybe_rotate_for_topic_shift(
    db: AsyncSession,
    settings: Settings,
    chat: Chat,
    user_text: str,
) -> Chat:
    if not settings.topic_shift_enabled or not user_text.strip():
        return chat

    message_count = await count_messages_in_thread(db, chat)
    if message_count < settings.topic_shift_min_thread_messages:
        return chat

    recent_user_messages = await get_recent_user_messages_in_thread(
        db,
        chat,
        limit=settings.topic_shift_recent_user_messages,
    )
    if not recent_user_messages:
        return chat

    from bark.memory.embeddings import embed_text, embed_texts, max_cosine_similarity

    try:
        query_embedding, _ = await embed_text(settings, user_text)
        recent_texts = [message.content for message in recent_user_messages]
        recent_embeddings, _ = await embed_texts(settings, recent_texts)
    except Exception:
        return chat

    best_similarity = max_cosine_similarity(query_embedding, recent_embeddings)
    if best_similarity >= settings.topic_shift_similarity_threshold:
        return chat

    return await rotate_thread(db, settings, chat)


async def save_message(
    db: AsyncSession,
    chat: Chat,
    role: str,
    content: str,
    tool_calls: dict | None = None,
) -> Message:
    msg = Message(
        chat_id=chat.telegram_chat_id,
        thread_id=chat.thread_id,
        role=role,
        content=content,
        tool_calls=tool_calls,
    )
    db.add(msg)
    await db.commit()
    await db.refresh(msg)
    return msg


async def build_message_history(
    db: AsyncSession,
    settings: Settings,
    chat: Chat,
) -> list[ModelMessage]:
    from bark.memory.compaction import maybe_compact_history

    messages = await load_messages_for_thread(db, chat)
    messages = await maybe_compact_history(db, settings, chat, messages)

    history: list[ModelMessage] = []
    for msg in messages:
        if msg.role == "user":
            history.append(ModelRequest(parts=[UserPromptPart(content=msg.content)]))
        elif msg.role == "assistant":
            history.append(ModelResponse(parts=[TextPart(content=msg.content)]))
    return history


def history_token_count(messages: list[Message]) -> int:
    return sum(count_tokens(m.content) for m in messages)
