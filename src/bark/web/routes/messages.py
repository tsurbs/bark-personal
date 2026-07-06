"""Message history REST endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings, get_settings
from bark.db.models import Message
from bark.db.session import get_db
from bark.memory.store import (
    find_newest_leaf_descendant,
    get_or_create_chat,
    get_sibling_ids,
    load_messages_for_thread,
    set_active_leaf,
)
from bark.web.auth import SessionPayload, require_session
from bark.web.message_meta import (
    ArtifactRefMeta,
    AttachmentMeta,
    LlmDebugMeta,
    StageMeta,
    web_meta_for_api,
)

router = APIRouter(prefix="/threads", tags=["messages"])


class MessageItem(BaseModel):
    id: str
    thread_id: str
    role: str
    content: str
    created_at: datetime
    parent_id: str | None = None
    sibling_ids: list[str] | None = None
    stage: StageMeta | None = None
    attachments: list[AttachmentMeta] | None = None
    artifact_ref: ArtifactRefMeta | None = None
    llm_debug: LlmDebugMeta | None = None


class MessageListResponse(BaseModel):
    thread_id: str
    messages: list[MessageItem]


class BranchRequest(BaseModel):
    message_id: str


def _session_dep(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> SessionPayload:
    return require_session(request, settings.web_session_secret)


async def _messages_to_items(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
    messages: list[Message],
) -> list[MessageItem]:
    items: list[MessageItem] = []
    for m in messages:
        stage, attachments, artifact_ref, llm_debug = web_meta_for_api(m.web_meta)
        siblings = await get_sibling_ids(db, chat_id, thread_id, m.parent_id, m.id)
        items.append(
            MessageItem(
                id=m.id,
                thread_id=m.thread_id,
                role=m.role,
                content=m.content,
                created_at=m.created_at,
                parent_id=m.parent_id,
                sibling_ids=siblings,
                stage=stage,
                attachments=attachments,
                artifact_ref=artifact_ref,
                llm_debug=llm_debug,
            )
        )
    return items


@router.get("/{thread_id}/messages", response_model=MessageListResponse)
async def list_messages(
    thread_id: str,
    since: datetime | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    session: SessionPayload = Depends(_session_dep),
) -> MessageListResponse:
    chat = await get_or_create_chat(db, session.chat_id)
    saved_thread = chat.thread_id
    chat.thread_id = thread_id
    try:
        messages = await load_messages_for_thread(db, chat)
    finally:
        chat.thread_id = saved_thread

    if since is not None:
        if since.tzinfo is not None:
            since = since.astimezone(UTC).replace(tzinfo=None)
        messages = [m for m in messages if m.created_at > since]

    items = await _messages_to_items(db, chat.id, thread_id, messages)
    return MessageListResponse(thread_id=thread_id, messages=items)


@router.post("/{thread_id}/branch", response_model=MessageListResponse)
async def switch_branch(
    thread_id: str,
    payload: BranchRequest,
    db: AsyncSession = Depends(get_db),
    session: SessionPayload = Depends(_session_dep),
) -> MessageListResponse:
    chat = await get_or_create_chat(db, session.chat_id)
    result = await db.execute(
        select(Message).where(
            Message.id == payload.message_id,
            Message.chat_id == chat.id,
            Message.thread_id == thread_id,
        )
    )
    target = result.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="Message not found")

    leaf_id = await find_newest_leaf_descendant(db, chat.id, thread_id, payload.message_id)
    await set_active_leaf(db, chat.id, thread_id, leaf_id)

    saved_thread = chat.thread_id
    chat.thread_id = thread_id
    try:
        messages = await load_messages_for_thread(db, chat)
    finally:
        chat.thread_id = saved_thread

    items = await _messages_to_items(db, chat.id, thread_id, messages)
    return MessageListResponse(thread_id=thread_id, messages=items)
