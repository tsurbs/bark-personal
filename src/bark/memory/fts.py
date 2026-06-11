"""PostgreSQL full-text search for long-term memory."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.db.models import Memory
from bark.memory.store import count_tokens

if TYPE_CHECKING:
    from bark.conversation.tokens import TurnTokenTracker

FTS_CONFIG = "english"


async def _recent_memories(db: AsyncSession, top_k: int) -> list[Memory]:
    result = await db.execute(select(Memory).order_by(Memory.created_at.desc()).limit(top_k))
    return list(result.scalars().all())


async def search_memories(
    db: AsyncSession,
    settings: Settings,
    query: str,
    *,
    limit: int | None = None,
    token_tracker: TurnTokenTracker | None = None,
) -> list[Memory]:
    top_k = limit or settings.memory_top_k
    query = query.strip()
    if token_tracker is not None and query:
        token_tracker.record_estimate(
            "memory search: query",
            count_tokens(query),
            "FTS (local, no API tokens)",
        )
    if not query:
        return await _recent_memories(db, top_k)

    tsquery = func.plainto_tsquery(FTS_CONFIG, query)
    rank = func.ts_rank_cd(Memory.content_tsv, tsquery)
    result = await db.execute(
        select(Memory)
        .where(Memory.content_tsv.bool_op("@@")(tsquery))
        .order_by(rank.desc())
        .limit(top_k)
    )
    rows = list(result.scalars().all())
    if rows:
        return rows

    return await _recent_memories(db, top_k)
