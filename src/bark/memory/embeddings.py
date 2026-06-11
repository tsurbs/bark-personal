"""Embedding generation and vector search."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.db.models import Memory

if TYPE_CHECKING:
    from bark.conversation.tokens import TurnTokenTracker
from bark.memory.store import count_tokens


def _embedding_client(settings: Settings) -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
    )


def cosine_similarity(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def max_cosine_similarity(query: list[float], candidates: list[list[float]]) -> float:
    if not candidates:
        return 1.0
    return max(cosine_similarity(query, candidate) for candidate in candidates)


async def embed_text(settings: Settings, text: str) -> tuple[list[float], int]:
    """Return embedding vector and input token count from the provider."""
    client = _embedding_client(settings)
    response = await client.embeddings.create(
        model=settings.embedding_model,
        input=text,
    )
    usage = getattr(response, "usage", None)
    tokens = usage.prompt_tokens if usage is not None else count_tokens(text)
    return response.data[0].embedding, tokens


async def embed_texts(settings: Settings, texts: list[str]) -> tuple[list[list[float]], int]:
    """Return embedding vectors and total input token count for a batch."""
    if not texts:
        return [], 0
    client = _embedding_client(settings)
    response = await client.embeddings.create(
        model=settings.embedding_model,
        input=texts,
    )
    usage = getattr(response, "usage", None)
    tokens = usage.prompt_tokens if usage is not None else sum(count_tokens(text) for text in texts)
    ordered = sorted(response.data, key=lambda item: item.index)
    return [item.embedding for item in ordered], tokens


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
