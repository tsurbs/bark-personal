"""Merge conversation threads within a chat."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings
from bark.db.models import Chat, Message, Summary
from bark.memory.message_search import search_past_messages
from bark.memory.store import (
    find_newest_leaf_descendant,
    get_active_leaf_id,
    load_messages_by_thread_id,
    set_active_leaf,
)

FTS_CONFIG = "english"


@dataclass(frozen=True)
class ThreadMergeResult:
    source_thread_id: str
    target_thread_id: str
    messages_merged: int
    summaries_deleted: int
    active_thread_updated: bool


async def find_past_thread_for_merge(
    db: AsyncSession,
    settings: Settings,
    chat_id: int | str,
    current_thread_id: str,
    query: str,
) -> tuple[str, str | None] | None:
    """Return (thread_id, summary_snippet) for the best-matching past thread, or None."""
    query = query.strip()
    if query:
        content_tsv = func.to_tsvector(FTS_CONFIG, Summary.summary)
        tsquery = func.plainto_tsquery(FTS_CONFIG, query)
        rank = func.ts_rank_cd(content_tsv, tsquery)
        result = await db.execute(
            select(Summary)
            .where(
                Summary.chat_id == chat_id,
                Summary.thread_id.is_not(None),
                Summary.thread_id != current_thread_id,
                content_tsv.bool_op("@@")(tsquery),
            )
            .order_by(rank.desc(), Summary.created_at.desc())
            .limit(1)
        )
        summary = result.scalar_one_or_none()
        if summary is not None and summary.thread_id is not None:
            snippet = _summary_snippet(summary.summary)
            return summary.thread_id, snippet

        pattern = f"%{query}%"
        result = await db.execute(
            select(Summary)
            .where(
                Summary.chat_id == chat_id,
                Summary.thread_id.is_not(None),
                Summary.thread_id != current_thread_id,
                Summary.summary.ilike(pattern),
            )
            .order_by(Summary.created_at.desc())
            .limit(1)
        )
        summary = result.scalar_one_or_none()
        if summary is not None and summary.thread_id is not None:
            snippet = _summary_snippet(summary.summary)
            return summary.thread_id, snippet

        messages = await search_past_messages(
            db,
            settings,
            chat_id,
            current_thread_id,
            query,
            limit=1,
        )
        if messages:
            snippet = _summary_snippet(messages[0].content)
            return messages[0].thread_id, snippet

    result = await db.execute(
        select(Message.thread_id)
        .where(
            Message.chat_id == chat_id,
            Message.thread_id != current_thread_id,
        )
        .group_by(Message.thread_id)
        .order_by(func.max(Message.created_at).desc())
        .limit(1)
    )
    thread_id = result.scalar_one_or_none()
    if thread_id is None:
        return None
    return thread_id, None


async def merge_threads(
    db: AsyncSession,
    settings: Settings,
    chat: Chat,
    source_thread_id: str,
    target_thread_id: str,
) -> ThreadMergeResult:
    """Reassign source messages to target, drop stale summaries, fix active thread."""
    del settings  # reserved for future search/merge policy hooks
    if source_thread_id == target_thread_id:
        return ThreadMergeResult(
            source_thread_id=source_thread_id,
            target_thread_id=target_thread_id,
            messages_merged=0,
            summaries_deleted=0,
            active_thread_updated=False,
        )

    chat_id = chat.id

    count_result = await db.execute(
        select(func.count())
        .select_from(Message)
        .where(
            Message.chat_id == chat_id,
            Message.thread_id == source_thread_id,
        )
    )
    messages_merged = count_result.scalar_one()

    source_messages = await load_messages_by_thread_id(db, chat_id, source_thread_id)
    source_ids = {m.id for m in source_messages}
    root_ids = [
        m.id
        for m in source_messages
        if m.parent_id is None or m.parent_id not in source_ids
    ]
    target_leaf = await get_active_leaf_id(db, chat_id, target_thread_id)

    await db.execute(
        update(Message)
        .where(
            Message.chat_id == chat_id,
            Message.thread_id == source_thread_id,
        )
        .values(thread_id=target_thread_id)
    )

    if target_leaf and root_ids:
        await db.execute(
            update(Message)
            .where(Message.id.in_(root_ids))
            .values(parent_id=target_leaf)
        )
        newest_source = max(source_messages, key=lambda m: (m.created_at, m.id))
        new_leaf = await find_newest_leaf_descendant(
            db, chat_id, target_thread_id, newest_source.id
        )
        await set_active_leaf(db, chat_id, target_thread_id, new_leaf)

    delete_result = await db.execute(
        delete(Summary).where(
            Summary.chat_id == chat_id,
            Summary.thread_id.in_([source_thread_id, target_thread_id]),
        )
    )
    summaries_deleted = delete_result.rowcount or 0

    active_thread_updated = chat.thread_id == source_thread_id
    if active_thread_updated:
        chat.thread_id = target_thread_id

    await db.commit()

    return ThreadMergeResult(
        source_thread_id=source_thread_id,
        target_thread_id=target_thread_id,
        messages_merged=messages_merged,
        summaries_deleted=summaries_deleted,
        active_thread_updated=active_thread_updated,
    )


def _summary_snippet(text: str, max_len: int = 120) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 3] + "..."
