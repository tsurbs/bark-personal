"""Full-text search over past conversation messages."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.db.models import Message

FTS_CONFIG = "english"


async def _recent_past_messages(
    db: AsyncSession,
    chat_id: int | str,
    current_thread_id: str,
    limit: int,
) -> list[Message]:
    result = await db.execute(
        select(Message)
        .where(
            Message.chat_id == chat_id,
            Message.thread_id != current_thread_id,
        )
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def search_past_messages(
    db: AsyncSession,
    settings: Settings,
    chat_id: int | str,
    current_thread_id: str,
    query: str,
    *,
    limit: int | None = None,
) -> list[Message]:
    """Search messages from earlier sessions in the same chat."""
    top_k = limit or settings.conversation_recall_limit
    query = query.strip()
    if not query:
        rows = await _recent_past_messages(db, chat_id, current_thread_id, top_k)
        rows.reverse()
        return rows

    content_tsv = func.to_tsvector(FTS_CONFIG, Message.content)
    tsquery = func.plainto_tsquery(FTS_CONFIG, query)
    rank = func.ts_rank_cd(content_tsv, tsquery)
    result = await db.execute(
        select(Message)
        .where(
            Message.chat_id == chat_id,
            Message.thread_id != current_thread_id,
            content_tsv.bool_op("@@")(tsquery),
        )
        .order_by(rank.desc(), Message.created_at.desc())
        .limit(top_k)
    )
    rows = list(result.scalars().all())
    if rows:
        rows.reverse()
        return rows

    pattern = f"%{query}%"
    result = await db.execute(
        select(Message)
        .where(
            Message.chat_id == chat_id,
            Message.thread_id != current_thread_id,
            Message.content.ilike(pattern),
        )
        .order_by(Message.created_at.desc())
        .limit(top_k)
    )
    rows = list(result.scalars().all())
    rows.reverse()
    return rows
