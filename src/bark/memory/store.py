"""Conversation history persistence and loading."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import tiktoken
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, UserPromptPart
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.db.models import WEB_OWNER_ID, WEB_SURFACE, Chat, Message, ThreadMeta

_AUTO_PARENT: object = object()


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
    chat_id: int | str,
    kind: str = "private",
) -> Chat:
    """Resolve a chat by Telegram chat id (int) or internal UUID (str)."""
    if isinstance(chat_id, str):
        result = await db.execute(select(Chat).where(Chat.id == chat_id))
    else:
        result = await db.execute(select(Chat).where(Chat.telegram_chat_id == chat_id))
    chat = result.scalar_one_or_none()
    if chat is None:
        if isinstance(chat_id, str):
            raise ValueError(f"Chat not found: {chat_id}")
        chat = Chat(telegram_chat_id=chat_id, kind=kind, surface="telegram")
        db.add(chat)
        await db.commit()
        await db.refresh(chat)
    return chat


async def get_or_create_web_chat(
    db: AsyncSession,
    owner_id: str = WEB_OWNER_ID,
) -> Chat:
    """Return the single-owner web surface chat, creating it if needed."""
    result = await db.execute(
        select(Chat).where(Chat.surface == WEB_SURFACE, Chat.owner_id == owner_id)
    )
    chat = result.scalar_one_or_none()
    if chat is None:
        chat = Chat(surface=WEB_SURFACE, owner_id=owner_id, kind="private")
        db.add(chat)
        await db.commit()
        await db.refresh(chat)
    elif not chat.thread_id.strip():
        chat.thread_id = str(uuid.uuid4())
        await db.commit()
        await db.refresh(chat)
    return chat


async def get_active_leaf_id(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
) -> str | None:
    """Return the active leaf for a thread, falling back to the latest message."""
    result = await db.execute(
        select(ThreadMeta.active_leaf_id).where(
            ThreadMeta.chat_id == chat_id,
            ThreadMeta.thread_id == thread_id,
        )
    )
    leaf_id = result.scalar_one_or_none()
    if leaf_id:
        exists = await db.execute(
            select(Message.id).where(
                Message.id == leaf_id,
                Message.chat_id == chat_id,
                Message.thread_id == thread_id,
            )
        )
        if exists.scalar_one_or_none():
            return leaf_id

    result = await db.execute(
        select(Message.id)
        .where(
            Message.chat_id == chat_id,
            Message.thread_id == thread_id,
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def set_active_leaf(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
    message_id: str,
) -> None:
    """Persist the active conversation branch leaf for a thread."""
    result = await db.execute(
        select(ThreadMeta).where(
            ThreadMeta.chat_id == chat_id,
            ThreadMeta.thread_id == thread_id,
        )
    )
    meta = result.scalar_one_or_none()
    if meta is None:
        meta = ThreadMeta(
            chat_id=chat_id,
            thread_id=thread_id,
            active_leaf_id=message_id,
        )
        db.add(meta)
    else:
        meta.active_leaf_id = message_id
    await db.commit()


async def _load_path_to_leaf(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
    leaf_id: str,
) -> list[Message]:
    """Walk parent_id chain from leaf to root, return chronological order."""
    path: list[Message] = []
    current_id: str | None = leaf_id
    seen: set[str] = set()

    while current_id and current_id not in seen:
        seen.add(current_id)
        result = await db.execute(
            select(Message).where(
                Message.id == current_id,
                Message.chat_id == chat_id,
                Message.thread_id == thread_id,
            )
        )
        msg = result.scalar_one_or_none()
        if msg is None:
            break
        path.append(msg)
        current_id = msg.parent_id

    path.reverse()
    return path


async def find_newest_leaf_descendant(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
    message_id: str,
) -> str:
    """Descend from message_id to the newest leaf in its subtree."""
    result = await db.execute(
        select(Message).where(
            Message.chat_id == chat_id,
            Message.thread_id == thread_id,
        )
    )
    messages = list(result.scalars().all())
    children: dict[str | None, list[Message]] = {}
    for msg in messages:
        children.setdefault(msg.parent_id, []).append(msg)

    for child_list in children.values():
        child_list.sort(key=lambda m: (m.created_at, m.id))

    def newest_leaf(start_id: str) -> str:
        kids = children.get(start_id, [])
        if not kids:
            return start_id
        return newest_leaf(kids[-1].id)

    return newest_leaf(message_id)


async def get_sibling_ids(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
    parent_id: str | None,
    current_id: str,
) -> list[str] | None:
    """Return ordered sibling ids when more than one message shares parent_id."""
    if parent_id is None:
        # Root-level siblings: messages with no parent in this thread
        query = select(Message.id).where(
            Message.chat_id == chat_id,
            Message.thread_id == thread_id,
            Message.parent_id.is_(None),
        )
    else:
        query = select(Message.id).where(
            Message.chat_id == chat_id,
            Message.thread_id == thread_id,
            Message.parent_id == parent_id,
        )
    query = query.order_by(Message.created_at.asc(), Message.id.asc())
    result = await db.execute(query)
    siblings = list(result.scalars().all())
    if len(siblings) <= 1:
        return None
    return siblings


async def load_messages_for_thread(db: AsyncSession, chat: Chat) -> list[Message]:
    """Load the active conversation path for the chat's current thread."""
    leaf_id = await get_active_leaf_id(db, chat.id, chat.thread_id)
    if leaf_id is None:
        return []
    return await _load_path_to_leaf(db, chat.id, chat.thread_id, leaf_id)


async def load_messages_by_thread_id(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
) -> list[Message]:
    result = await db.execute(
        select(Message)
        .where(
            Message.chat_id == chat_id,
            Message.thread_id == thread_id,
        )
        .order_by(Message.created_at.asc())
    )
    return list(result.scalars().all())


async def get_latest_message_in_thread(db: AsyncSession, chat: Chat) -> Message | None:
    result = await db.execute(
        select(Message)
        .where(
            Message.chat_id == chat.id,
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


async def start_new_thread_fast(db: AsyncSession, chat: Chat) -> tuple[Chat, str | None]:
    """Assign a new thread_id immediately without LLM summarization."""
    old_thread_id = chat.thread_id or None
    chat.thread_id = str(uuid.uuid4())
    await db.commit()
    await db.refresh(chat)
    return chat, old_thread_id


async def summarize_thread_background(
    settings: Settings,
    chat_id: str,
    old_thread_id: str,
) -> None:
    """Summarize a rotated-away thread without blocking the caller."""
    from bark.db.session import AsyncSessionLocal
    from bark.memory.compaction import summarize_session

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Chat).where(Chat.id == chat_id))
        chat = result.scalar_one_or_none()
        if chat is None:
            return
        messages = await load_messages_by_thread_id(db, chat.id, old_thread_id)
        if not messages:
            return
        summary = await summarize_session(db, settings, chat, messages, old_thread_id)
        if summary is not None:
            await db.commit()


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
            Message.chat_id == chat.id,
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
            Message.chat_id == chat.id,
            Message.thread_id == chat.thread_id,
            Message.role == "user",
        )
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def detect_topic_shift(
    db: AsyncSession,
    settings: Settings,
    chat: Chat,
    user_text: str,
) -> str | None:
    """Return a human-readable reason if the message looks like a topic shift."""
    if not settings.topic_shift_enabled or not user_text.strip():
        return None

    message_count = await count_messages_in_thread(db, chat)
    if message_count < settings.topic_shift_min_thread_messages:
        return None

    recent_user_messages = await get_recent_user_messages_in_thread(
        db,
        chat,
        limit=settings.topic_shift_recent_user_messages,
    )
    if not recent_user_messages:
        return None

    from bark.memory.embeddings import embed_text, embed_texts, max_cosine_similarity

    try:
        query_embedding, _ = await embed_text(settings, user_text)
        recent_texts = [message.content for message in recent_user_messages]
        recent_embeddings, _ = await embed_texts(settings, recent_texts)
    except Exception:
        return None

    best_similarity = max_cosine_similarity(query_embedding, recent_embeddings)
    if best_similarity >= settings.topic_shift_similarity_threshold:
        return None

    return "This message looks unrelated to the current conversation thread."


async def maybe_rotate_for_topic_shift(
    db: AsyncSession,
    settings: Settings,
    chat: Chat,
    user_text: str,
) -> Chat:
    reason = await detect_topic_shift(db, settings, chat, user_text)
    if reason is None:
        return chat
    return await rotate_thread(db, settings, chat)


async def save_message(
    db: AsyncSession,
    chat: Chat,
    role: str,
    content: str,
    tool_calls: dict | None = None,
    *,
    parent_id: str | None | object = _AUTO_PARENT,
) -> Message:
    if parent_id is _AUTO_PARENT:
        parent_id = await get_active_leaf_id(db, chat.id, chat.thread_id)

    msg = Message(
        chat_id=chat.id,
        thread_id=chat.thread_id,
        parent_id=parent_id,
        role=role,
        content=content,
        tool_calls=tool_calls,
    )
    db.add(msg)
    await db.commit()
    await db.refresh(msg)
    await set_active_leaf(db, chat.id, chat.thread_id, msg.id)
    return msg


async def build_message_history(
    db: AsyncSession,
    settings: Settings,
    chat: Chat,
    *,
    leaf_message_id: str | None = None,
) -> list[ModelMessage]:
    from bark.memory.compaction import maybe_compact_history

    if leaf_message_id is not None:
        messages = await _load_path_to_leaf(db, chat.id, chat.thread_id, leaf_message_id)
    else:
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
