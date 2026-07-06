"""Thread metadata: custom titles and soft-deleted threads."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.db.models import Chat, Message, Summary, ThreadMeta
from bark.memory.store import load_messages_by_thread_id


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


async def get_thread_meta_map(
    db: AsyncSession,
    chat_id: str,
) -> dict[str, ThreadMeta]:
    result = await db.execute(select(ThreadMeta).where(ThreadMeta.chat_id == chat_id))
    return {row.thread_id: row for row in result.scalars().all()}


async def upsert_thread_title(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
    title: str,
) -> ThreadMeta:
    title = title.strip()
    if not title:
        raise ValueError("Title cannot be empty")

    result = await db.execute(
        select(ThreadMeta).where(
            ThreadMeta.chat_id == chat_id,
            ThreadMeta.thread_id == thread_id,
        )
    )
    meta = result.scalar_one_or_none()
    if meta is None:
        meta = ThreadMeta(chat_id=chat_id, thread_id=thread_id, title=title)
        db.add(meta)
    else:
        if meta.deleted_at is not None:
            raise ValueError("Thread not found")
        meta.title = title
    await db.commit()
    await db.refresh(meta)
    return meta


async def set_auto_thread_title(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
    title: str,
) -> bool:
    """Set title only when the thread has no custom title yet."""
    title = title.strip()
    if not title:
        return False

    result = await db.execute(
        select(ThreadMeta).where(
            ThreadMeta.chat_id == chat_id,
            ThreadMeta.thread_id == thread_id,
        )
    )
    meta = result.scalar_one_or_none()
    if meta is not None and meta.title:
        return False
    if meta is not None and meta.deleted_at is not None:
        return False
    if meta is None:
        meta = ThreadMeta(chat_id=chat_id, thread_id=thread_id, title=title)
        db.add(meta)
    else:
        meta.title = title
    await db.commit()
    return True


@dataclass
class ThreadDeleteResult:
    thread_id: str
    keep_context: bool
    active_thread_id: str
    created_new_thread: bool


async def thread_exists(
    db: AsyncSession,
    chat: Chat,
    thread_id: str,
) -> bool:
    if thread_id == chat.thread_id:
        return True
    msg = await db.execute(
        select(Message.id)
        .where(Message.chat_id == chat.id, Message.thread_id == thread_id)
        .limit(1)
    )
    if msg.scalar_one_or_none() is not None:
        return True
    summary = await db.execute(
        select(Summary.id)
        .where(Summary.chat_id == chat.id, Summary.thread_id == thread_id)
        .limit(1)
    )
    if summary.scalar_one_or_none() is not None:
        return True
    meta = await db.execute(
        select(ThreadMeta.id)
        .where(
            ThreadMeta.chat_id == chat.id,
            ThreadMeta.thread_id == thread_id,
            ThreadMeta.deleted_at.is_(None),
        )
        .limit(1)
    )
    return meta.scalar_one_or_none() is not None


async def _pick_fallback_thread(db: AsyncSession, chat: Chat, *, exclude: str) -> str | None:
    result = await db.execute(
        select(Message.thread_id, func.max(Message.created_at))
        .where(Message.chat_id == chat.id, Message.thread_id != exclude)
        .group_by(Message.thread_id)
        .order_by(func.max(Message.created_at).desc())
        .limit(1)
    )
    row = result.first()
    if row is None:
        return None
    thread_id = row[0]
    meta_map = await get_thread_meta_map(db, chat.id)
    meta = meta_map.get(thread_id)
    if meta is not None and meta.deleted_at is not None:
        return None
    return thread_id


async def delete_thread(
    db: AsyncSession,
    settings: Settings,
    chat: Chat,
    thread_id: str,
    *,
    keep_context: bool,
) -> ThreadDeleteResult:
    if not await thread_exists(db, chat, thread_id):
        raise ValueError("Thread not found")

    messages = await load_messages_by_thread_id(db, chat.id, thread_id)

    if keep_context and messages:
        from bark.memory.compaction import summarize_session

        summary_exists = await db.execute(
            select(Summary.id)
            .where(Summary.chat_id == chat.id, Summary.thread_id == thread_id)
            .limit(1)
        )
        if summary_exists.scalar_one_or_none() is None:
            await summarize_session(db, settings, chat, messages, thread_id)

    await db.execute(
        delete(Message).where(
            Message.chat_id == chat.id,
            Message.thread_id == thread_id,
        )
    )

    if not keep_context:
        await db.execute(
            delete(Summary).where(
                Summary.chat_id == chat.id,
                Summary.thread_id == thread_id,
            )
        )

    result = await db.execute(
        select(ThreadMeta).where(
            ThreadMeta.chat_id == chat.id,
            ThreadMeta.thread_id == thread_id,
        )
    )
    meta = result.scalar_one_or_none()
    if meta is None:
        meta = ThreadMeta(chat_id=chat.id, thread_id=thread_id)
        db.add(meta)
    meta.deleted_at = _utcnow()

    created_new_thread = False
    if chat.thread_id == thread_id:
        fallback = await _pick_fallback_thread(db, chat, exclude=thread_id)
        if fallback is not None:
            chat.thread_id = fallback
        else:
            chat.thread_id = str(uuid.uuid4())
            created_new_thread = True

    await db.commit()
    await db.refresh(chat)

    return ThreadDeleteResult(
        thread_id=thread_id,
        keep_context=keep_context,
        active_thread_id=chat.thread_id,
        created_new_thread=created_new_thread,
    )


def derive_thread_title(first_user_content: str | None, thread_id: str) -> str:
    if first_user_content:
        if len(first_user_content) > 60:
            return first_user_content[:60] + "…"
        return first_user_content
    return thread_id[:8]
