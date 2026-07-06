"""Auto-generate short thread titles with a cheap LLM."""

from __future__ import annotations

import asyncio
import re

import logfire
from openai import AsyncOpenAI
from sqlalchemy import func, select

from bark.config import Settings
from bark.db.models import Message, ThreadMeta
from bark.memory.thread_meta import set_auto_thread_title


def _clean_title(raw: str) -> str:
    title = raw.strip().strip("\"'`")
    title = re.sub(r"\s+", " ", title)
    if len(title) > 256:
        title = title[:253] + "…"
    return title


async def _generate_title(
    settings: Settings,
    user_text: str,
    assistant_text: str | None = None,
) -> str | None:
    user_text = user_text.strip()
    if not user_text:
        return None

    context = user_text[:2000]
    if assistant_text and assistant_text.strip():
        context += f"\n\nAssistant: {assistant_text.strip()[:1000]}"

    client = AsyncOpenAI(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
    )
    try:
        response = await client.chat.completions.create(
            model=settings.thread_naming_model,
            max_tokens=24,
            temperature=0.2,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Write a short chat title (3–6 words). "
                        "No quotes, punctuation at the end, or markdown. "
                        "Reply with only the title."
                    ),
                },
                {"role": "user", "content": context},
            ],
        )
    except Exception:
        logfire.warning("thread title generation failed", model=settings.thread_naming_model)
        return None

    raw = response.choices[0].message.content or ""
    title = _clean_title(raw)
    return title or None


async def name_thread_background(
    settings: Settings,
    chat_id: str,
    thread_id: str,
) -> str | None:
    """Name a thread after its first exchange if it has no title yet."""
    if not settings.thread_naming_enabled:
        return None

    from bark.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        meta_result = await db.execute(
            select(ThreadMeta).where(
                ThreadMeta.chat_id == chat_id,
                ThreadMeta.thread_id == thread_id,
            )
        )
        meta = meta_result.scalar_one_or_none()
        if meta is not None and meta.title:
            return None
        if meta is not None and meta.deleted_at is not None:
            return None

        count_result = await db.execute(
            select(func.count())
            .select_from(Message)
            .where(
                Message.chat_id == chat_id,
                Message.thread_id == thread_id,
                Message.role == "user",
            )
        )
        if int(count_result.scalar_one()) != 1:
            return None

        first_user = await db.execute(
            select(Message)
            .where(
                Message.chat_id == chat_id,
                Message.thread_id == thread_id,
                Message.role == "user",
            )
            .order_by(Message.created_at.asc())
            .limit(1)
        )
        user_msg = first_user.scalar_one_or_none()
        if user_msg is None or not user_msg.content.strip():
            return None

        assistant_result = await db.execute(
            select(Message)
            .where(
                Message.chat_id == chat_id,
                Message.thread_id == thread_id,
                Message.role == "assistant",
            )
            .order_by(Message.created_at.asc())
            .limit(1)
        )
        assistant_msg = assistant_result.scalar_one_or_none()
        assistant_text = assistant_msg.content if assistant_msg else None

        title = await _generate_title(settings, user_msg.content, assistant_text)
        if not title:
            return None

        saved = await set_auto_thread_title(db, chat_id, thread_id, title)
        if not saved:
            return None

        try:
            from bark.web.ws import manager

            await manager.emit(chat_id, "thread.named", thread_id=thread_id, title=title)
        except Exception:
            pass

        return title


def schedule_thread_naming(settings: Settings, chat_id: str, thread_id: str) -> None:
    """Fire-and-forget background title generation."""
    asyncio.create_task(name_thread_background(settings, chat_id, thread_id))
