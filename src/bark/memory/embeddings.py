"""Embedding generation and vector search."""

from __future__ import annotations

from typing import TYPE_CHECKING

from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.db.models import Memory

if TYPE_CHECKING:
    from bark.conversation.tokens import TurnTokenTracker
from bark.memory.store import count_tokens


async def embed_text(settings: Settings, text: str) -> tuple[list[float], int]:
    """Return embedding vector and input token count from the provider."""
    client = AsyncOpenAI(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
    )
    response = await client.embeddings.create(
        model=settings.embedding_model,
        input=text,
    )
    usage = getattr(response, "usage", None)
    tokens = usage.prompt_tokens if usage is not None else count_tokens(text)
    return response.data[0].embedding, tokens


async def search_memories(
    db: AsyncSession,
    settings: Settings,
    query: str,
    *,
    limit: int | None = None,
    token_tracker: TurnTokenTracker | None = None,
) -> list[Memory]:
    top_k = limit or settings.memory_top_k
    try:
        query_embedding, embed_tokens = await embed_text(settings, query)
        if token_tracker is not None:
            token_tracker.record_api(
                "embedding: memory search",
                embed_tokens,
                0,
                settings.embedding_model,
            )
    except Exception:
        result = await db.execute(
            select(Memory).order_by(Memory.created_at.desc()).limit(top_k)
        )
        return list(result.scalars().all())

    distance = Memory.embedding.cosine_distance(query_embedding)
    result = await db.execute(
        select(Memory).where(Memory.embedding.is_not(None)).order_by(distance).limit(top_k)
    )
    rows = list(result.scalars().all())
    if rows:
        return rows

    result = await db.execute(select(Memory).order_by(Memory.created_at.desc()).limit(top_k))
    return list(result.scalars().all())
