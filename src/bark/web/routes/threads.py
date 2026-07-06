"""Thread list, create, switch, merge, rename, and delete."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings, get_settings
from bark.db.models import Message, Summary
from bark.db.session import get_db
from bark.memory.store import (
    get_or_create_chat,
    start_new_thread_fast,
    summarize_thread_background,
)
from bark.memory.thread_merge import find_past_thread_for_merge, merge_threads
from bark.memory.thread_meta import (
    delete_thread,
    derive_thread_title,
    get_thread_meta_map,
    thread_exists,
    upsert_thread_title,
)
from bark.web.auth import SessionPayload, require_session

router = APIRouter(prefix="/threads", tags=["threads"])


class ThreadSummary(BaseModel):
    thread_id: str
    title: str
    summary: str | None
    last_activity: datetime | None
    is_active: bool


class ThreadListResponse(BaseModel):
    chat_id: str
    active_thread_id: str
    threads: list[ThreadSummary]


class NewThreadResponse(BaseModel):
    thread_id: str


class SwitchThreadRequest(BaseModel):
    thread_id: str


class MergeThreadsRequest(BaseModel):
    query: str


class UpdateThreadRequest(BaseModel):
    title: str = Field(min_length=1, max_length=256)


class DeleteThreadRequest(BaseModel):
    keep_context: bool = False


class DeleteThreadResponse(BaseModel):
    thread_id: str
    keep_context: bool
    active_thread_id: str
    created_new_thread: bool


def _sort_dt(ts: datetime | None) -> datetime:
    """Normalize timestamps for sorting (DB may return naive or aware)."""
    if ts is None:
        return datetime.min
    if ts.tzinfo is not None:
        return ts.astimezone(UTC).replace(tzinfo=None)
    return ts


def _session_dep(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> SessionPayload:
    return require_session(request, settings.web_session_secret)


@router.get("", response_model=ThreadListResponse)
async def list_threads(
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session: SessionPayload = Depends(_session_dep),
) -> ThreadListResponse:
    chat = await get_or_create_chat(db, session.chat_id)
    meta_map = await get_thread_meta_map(db, chat.id)
    thread_ids: set[str] = {chat.thread_id}

    msg_threads = await db.execute(
        select(Message.thread_id).where(Message.chat_id == chat.id).distinct()
    )
    thread_ids.update(msg_threads.scalars().all())

    summary_rows = await db.execute(
        select(Summary).where(Summary.chat_id == chat.id, Summary.thread_id.is_not(None))
    )
    summaries_by_thread: dict[str, Summary] = {}
    for summary in summary_rows.scalars().all():
        if summary.thread_id:
            summaries_by_thread[summary.thread_id] = summary
            thread_ids.add(summary.thread_id)

    visible_thread_ids = {
        tid
        for tid in thread_ids
        if meta_map.get(tid) is None or meta_map[tid].deleted_at is None
    }

    last_activity: dict[str, datetime] = {}
    activity_result = await db.execute(
        select(Message.thread_id, func.max(Message.created_at))
        .where(Message.chat_id == chat.id)
        .group_by(Message.thread_id)
    )
    for thread_id, ts in activity_result.all():
        last_activity[thread_id] = ts

    threads: list[ThreadSummary] = []
    for thread_id in visible_thread_ids:
        summary_row = summaries_by_thread.get(thread_id)
        meta = meta_map.get(thread_id)
        first_msg = await db.execute(
            select(Message)
            .where(
                Message.chat_id == chat.id,
                Message.thread_id == thread_id,
                Message.role == "user",
            )
            .order_by(Message.created_at.asc())
            .limit(1)
        )
        first = first_msg.scalar_one_or_none()
        if meta and meta.title:
            title = meta.title
        else:
            title = derive_thread_title(first.content if first else None, thread_id)
        threads.append(
            ThreadSummary(
                thread_id=thread_id,
                title=title or thread_id[:8],
                summary=summary_row.summary if summary_row else None,
                last_activity=last_activity.get(thread_id),
                is_active=thread_id == chat.thread_id,
            )
        )

    threads.sort(key=lambda t: _sort_dt(t.last_activity), reverse=True)
    return ThreadListResponse(
        chat_id=chat.id,
        active_thread_id=chat.thread_id,
        threads=threads,
    )


@router.post("", response_model=NewThreadResponse)
async def create_thread(
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session: SessionPayload = Depends(_session_dep),
) -> NewThreadResponse:
    chat = await get_or_create_chat(db, session.chat_id)
    chat, old_thread_id = await start_new_thread_fast(db, chat)
    if old_thread_id:
        background_tasks.add_task(
            summarize_thread_background,
            settings,
            chat.id,
            old_thread_id,
        )
    return NewThreadResponse(thread_id=chat.thread_id)


@router.post("/{thread_id}/switch")
async def switch_thread(
    thread_id: str,
    db: AsyncSession = Depends(get_db),
    session: SessionPayload = Depends(_session_dep),
) -> dict[str, str]:
    chat = await get_or_create_chat(db, session.chat_id)
    meta_map = await get_thread_meta_map(db, chat.id)
    meta = meta_map.get(thread_id)
    if meta is not None and meta.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Thread not found")
    exists = await db.execute(
        select(Message.id)
        .where(Message.chat_id == chat.id, Message.thread_id == thread_id)
        .limit(1)
    )
    summary_exists = await db.execute(
        select(Summary.id)
        .where(Summary.chat_id == chat.id, Summary.thread_id == thread_id)
        .limit(1)
    )
    if exists.scalar_one_or_none() is None and summary_exists.scalar_one_or_none() is None:
        if thread_id != chat.thread_id:
            raise HTTPException(status_code=404, detail="Thread not found")
    chat.thread_id = thread_id
    await db.commit()
    return {"thread_id": thread_id}


@router.post("/merge")
async def merge_thread_route(
    body: MergeThreadsRequest,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session: SessionPayload = Depends(_session_dep),
) -> dict[str, str | int | bool]:
    chat = await get_or_create_chat(db, session.chat_id)
    match = await find_past_thread_for_merge(
        db, settings, chat.id, chat.thread_id, body.query
    )
    if match is None:
        raise HTTPException(status_code=404, detail="No matching past thread")
    source_thread_id, _snippet = match
    result = await merge_threads(db, settings, chat, source_thread_id, chat.thread_id)
    return {
        "source_thread_id": result.source_thread_id,
        "target_thread_id": result.target_thread_id,
        "messages_merged": result.messages_merged,
        "summaries_deleted": result.summaries_deleted,
        "active_thread_updated": result.active_thread_updated,
    }


@router.patch("/{thread_id}", response_model=ThreadSummary)
async def update_thread(
    thread_id: str,
    body: UpdateThreadRequest,
    db: AsyncSession = Depends(get_db),
    session: SessionPayload = Depends(_session_dep),
) -> ThreadSummary:
    chat = await get_or_create_chat(db, session.chat_id)
    if not await thread_exists(db, chat, thread_id):
        raise HTTPException(status_code=404, detail="Thread not found")
    try:
        meta = await upsert_thread_title(db, chat.id, thread_id, body.title)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    summary_row = await db.execute(
        select(Summary)
        .where(Summary.chat_id == chat.id, Summary.thread_id == thread_id)
        .order_by(Summary.created_at.desc())
        .limit(1)
    )
    summary = summary_row.scalar_one_or_none()
    activity = await db.execute(
        select(func.max(Message.created_at)).where(
            Message.chat_id == chat.id,
            Message.thread_id == thread_id,
        )
    )
    return ThreadSummary(
        thread_id=thread_id,
        title=meta.title or body.title,
        summary=summary.summary if summary else None,
        last_activity=activity.scalar_one_or_none(),
        is_active=thread_id == chat.thread_id,
    )


@router.delete("/{thread_id}", response_model=DeleteThreadResponse)
async def delete_thread_route(
    thread_id: str,
    body: DeleteThreadRequest,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session: SessionPayload = Depends(_session_dep),
) -> DeleteThreadResponse:
    chat = await get_or_create_chat(db, session.chat_id)
    try:
        result = await delete_thread(
            db,
            settings,
            chat,
            thread_id,
            keep_context=body.keep_context,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return DeleteThreadResponse(
        thread_id=result.thread_id,
        keep_context=result.keep_context,
        active_thread_id=result.active_thread_id,
        created_new_thread=result.created_new_thread,
    )
