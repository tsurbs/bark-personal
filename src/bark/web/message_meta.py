"""Persist and serialize web-only message metadata (stage artifacts, file attachments)."""

from __future__ import annotations

from typing import Any, TypedDict

from sqlalchemy.ext.asyncio import AsyncSession

from bark.agent.deps import StageArtifact
from bark.db.models import Chat, Message


class AttachmentMeta(TypedDict):
    url: str
    name: str
    mime: str


class StageMeta(TypedDict, total=False):
    kind: str
    title: str
    body: str
    url: str | None
    mime: str | None


class ArtifactRefMeta(TypedDict):
    artifact_id: str
    version: int
    kind: str
    title: str


class LlmDebugMeta(TypedDict):
    calls: list[dict[str, Any]]


def stage_from_artifact(artifact: StageArtifact) -> StageMeta:
    return StageMeta(
        kind=artifact.kind,
        title=artifact.title,
        body=artifact.body,
        url=artifact.url,
        mime=artifact.mime,
    )


def artifact_ref_from_stage(artifact: StageArtifact) -> ArtifactRefMeta:
    return ArtifactRefMeta(
        artifact_id=artifact.id,
        version=artifact.version,
        kind=artifact.kind,
        title=artifact.title,
    )


def artifact_message_content(artifact: StageArtifact) -> str:
    return artifact.title


async def save_artifact_message(
    db: AsyncSession,
    chat: Chat,
    artifact: StageArtifact,
) -> Message:
    """Persist a stage artifact as its own assistant message."""
    from bark.memory.store import get_active_leaf_id, set_active_leaf

    parent_id = await get_active_leaf_id(db, chat.id, chat.thread_id)
    msg = Message(
        chat_id=chat.id,
        thread_id=chat.thread_id,
        parent_id=parent_id,
        role="assistant",
        content=artifact_message_content(artifact),
        web_meta={"artifact_ref": artifact_ref_from_stage(artifact)},
    )
    db.add(msg)
    await db.commit()
    await db.refresh(msg)
    await set_active_leaf(db, chat.id, chat.thread_id, msg.id)
    return msg


async def append_message_attachments(
    db: AsyncSession,
    message: Message,
    attachments: list[AttachmentMeta],
) -> None:
    """Merge file attachments into an existing assistant message."""
    if not attachments:
        return
    meta: dict[str, Any] = dict(message.web_meta or {})
    existing: list[AttachmentMeta] = list(meta.get("attachments") or [])
    meta["attachments"] = existing + attachments
    message.web_meta = meta
    await db.commit()
    await db.refresh(message)


def web_meta_for_api(
    web_meta: dict | None,
) -> tuple[
    StageMeta | None,
    list[AttachmentMeta] | None,
    ArtifactRefMeta | None,
    LlmDebugMeta | None,
]:
    """Extract stage, attachments, artifact_ref, and llm_debug for the REST/WebSocket API."""
    if not web_meta:
        return None, None, None, None
    stage = web_meta.get("stage")
    attachments = web_meta.get("attachments")
    artifact_ref = web_meta.get("artifact_ref")
    llm_debug = web_meta.get("llm_debug")
    stage_out = StageMeta(**stage) if isinstance(stage, dict) else None
    attachments_out = (
        [AttachmentMeta(**item) for item in attachments]
        if isinstance(attachments, list)
        else None
    )
    artifact_ref_out = (
        ArtifactRefMeta(**artifact_ref) if isinstance(artifact_ref, dict) else None
    )
    llm_debug_out = LlmDebugMeta(**llm_debug) if isinstance(llm_debug, dict) else None
    return stage_out, attachments_out, artifact_ref_out, llm_debug_out
