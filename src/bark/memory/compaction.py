"""History compaction — only when token budget is exceeded."""

from __future__ import annotations

from datetime import datetime

import logfire
from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.db.models import Chat, Message, Summary
from bark.memory.store import history_token_count


async def _summarize(messages: list[Message], settings: Settings) -> str:
    client = AsyncOpenAI(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
    )
    transcript = "\n".join(f"{m.role}: {m.content}" for m in messages)
    response = await client.chat.completions.create(
        model=settings.fast_model,
        messages=[
            {
                "role": "system",
                "content": (
                    "Summarize this conversation for future context. "
                    "Preserve facts, decisions, open tasks, and preferences. Be concise."
                ),
            },
            {"role": "user", "content": transcript},
        ],
    )
    return response.choices[0].message.content or ""


async def summarize_session(
    db: AsyncSession,
    settings: Settings,
    chat: Chat,
    messages: list[Message],
    thread_id: str,
) -> Summary | None:
    if not messages:
        return None
    try:
        summary_text = await _summarize(messages, settings)
    except Exception:
        logfire.warning(
            "session summarization failed",
            chat_id=chat.telegram_chat_id,
            thread_id=thread_id,
            message_count=len(messages),
        )
        return None

    summary = Summary(
        chat_id=chat.telegram_chat_id,
        summary=summary_text,
        through_message_id=messages[-1].id,
        thread_id=thread_id,
    )
    try:
        from bark.memory.embeddings import embed_text

        embedding, _ = await embed_text(settings, summary_text)
        summary.embedding = embedding
    except Exception:
        pass

    db.add(summary)
    return summary


async def maybe_compact_history(
    db: AsyncSession,
    settings: Settings,
    chat: Chat,
    messages: list[Message],
) -> list[Message]:
    if not messages:
        return messages

    if history_token_count(messages) <= settings.history_token_budget:
        return messages

    keep_recent = 20
    if len(messages) <= keep_recent:
        return messages

    to_summarize = messages[:-keep_recent]
    recent = messages[-keep_recent:]

    summary_text = await _summarize(to_summarize, settings)
    summary = Summary(
        chat_id=chat.telegram_chat_id,
        summary=summary_text,
        through_message_id=to_summarize[-1].id,
    )
    db.add(summary)
    await db.commit()

    synthetic = Message(
        chat_id=chat.telegram_chat_id,
        thread_id=chat.thread_id,
        role="assistant",
        content=f"[Earlier conversation summary]\n{summary_text}",
    )
    return [synthetic, *recent]


async def get_latest_session_summary(
    db: AsyncSession,
    chat_id: int,
) -> tuple[str, datetime] | None:
    result = await db.execute(
        select(Summary)
        .where(Summary.chat_id == chat_id, Summary.thread_id.is_not(None))
        .order_by(Summary.created_at.desc())
        .limit(1)
    )
    row = result.scalar_one_or_none()
    if row is None:
        return None
    return row.summary, row.created_at


async def get_relevant_session_summary(
    db: AsyncSession,
    settings: Settings,
    chat_id: int,
    user_text: str,
) -> tuple[str, datetime] | None:
    if not user_text.strip():
        return await get_latest_session_summary(db, chat_id)

    try:
        from bark.memory.embeddings import embed_text

        query_embedding, _ = await embed_text(settings, user_text)
    except Exception:
        return await get_latest_session_summary(db, chat_id)

    distance = Summary.embedding.cosine_distance(query_embedding)
    result = await db.execute(
        select(Summary)
        .where(
            Summary.chat_id == chat_id,
            Summary.thread_id.is_not(None),
            Summary.embedding.is_not(None),
        )
        .order_by(distance)
        .limit(1)
    )
    row = result.scalar_one_or_none()
    if row is None:
        return await get_latest_session_summary(db, chat_id)
    return row.summary, row.created_at
