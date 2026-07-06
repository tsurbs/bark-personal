"""Persisted artifact CRUD."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.db.models import Artifact, ArtifactVersion


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


async def create_artifact(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
    *,
    kind: str,
    title: str,
    body: str = "",
    path: str | None = None,
    url: str | None = None,
    mime: str | None = None,
    session_id: str | None = None,
    status: str = "static",
    meta: dict | None = None,
    author: str = "agent",
) -> Artifact:
    now = _utcnow()
    artifact = Artifact(
        chat_id=chat_id,
        thread_id=thread_id,
        kind=kind,
        title=title,
        body=body,
        path=path,
        url=url,
        mime=mime,
        session_id=session_id,
        status=status,
        meta=meta,
        version=1,
        agent_read_version=1 if author == "agent" else 0,
        created_at=now,
        updated_at=now,
    )
    db.add(artifact)
    await db.flush()
    db.add(
        ArtifactVersion(
            artifact_id=artifact.id,
            version=1,
            body=body,
            author=author,
            created_at=now,
        )
    )
    await db.commit()
    await db.refresh(artifact)
    return artifact


async def update_artifact_body(
    db: AsyncSession,
    artifact_id: str,
    *,
    body: str,
    author: str,
    title: str | None = None,
) -> Artifact | None:
    result = await db.execute(select(Artifact).where(Artifact.id == artifact_id))
    artifact = result.scalar_one_or_none()
    if artifact is None:
        return None

    new_version = artifact.version + 1
    now = _utcnow()
    artifact.version = new_version
    artifact.body = body
    if title is not None:
        artifact.title = title
    artifact.updated_at = now
    if author == "agent":
        artifact.agent_read_version = new_version

    db.add(
        ArtifactVersion(
            artifact_id=artifact.id,
            version=new_version,
            body=body,
            author=author,
            created_at=now,
        )
    )
    await db.commit()
    await db.refresh(artifact)
    return artifact


async def get_artifact(db: AsyncSession, artifact_id: str) -> Artifact | None:
    result = await db.execute(select(Artifact).where(Artifact.id == artifact_id))
    return result.scalar_one_or_none()


async def find_artifact_by_title(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
    title: str,
) -> Artifact | None:
    result = await db.execute(
        select(Artifact)
        .where(
            Artifact.chat_id == chat_id,
            Artifact.thread_id == thread_id,
            func.lower(Artifact.title) == title.lower(),
        )
        .order_by(Artifact.updated_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def find_artifact_by_session(db: AsyncSession, session_id: str) -> Artifact | None:
    result = await db.execute(select(Artifact).where(Artifact.session_id == session_id))
    return result.scalar_one_or_none()


async def list_thread_artifacts(
    db: AsyncSession,
    chat_id: str,
    thread_id: str,
) -> list[Artifact]:
    result = await db.execute(
        select(Artifact)
        .where(
            Artifact.chat_id == chat_id,
            Artifact.thread_id == thread_id,
        )
        .order_by(Artifact.created_at.asc())
    )
    return list(result.scalars().all())


async def list_versions(db: AsyncSession, artifact_id: str) -> list[ArtifactVersion]:
    result = await db.execute(
        select(ArtifactVersion)
        .where(ArtifactVersion.artifact_id == artifact_id)
        .order_by(ArtifactVersion.version.asc())
    )
    return list(result.scalars().all())


async def get_version(
    db: AsyncSession,
    artifact_id: str,
    version: int,
) -> ArtifactVersion | None:
    result = await db.execute(
        select(ArtifactVersion).where(
            ArtifactVersion.artifact_id == artifact_id,
            ArtifactVersion.version == version,
        )
    )
    return result.scalar_one_or_none()


async def mark_agent_read(db: AsyncSession, artifact_id: str) -> None:
    result = await db.execute(select(Artifact).where(Artifact.id == artifact_id))
    artifact = result.scalar_one_or_none()
    if artifact is None:
        return
    artifact.agent_read_version = artifact.version
    await db.commit()


async def reactivate_terminal_artifact(
    db: AsyncSession,
    artifact_id: str,
    session_id: str,
) -> Artifact | None:
    result = await db.execute(select(Artifact).where(Artifact.id == artifact_id))
    artifact = result.scalar_one_or_none()
    if artifact is None or artifact.kind != "terminal":
        return None
    artifact.session_id = session_id
    artifact.status = "live"
    artifact.body = ""
    artifact.updated_at = _utcnow()
    await db.commit()
    await db.refresh(artifact)
    return artifact


async def set_artifact_status(
    db: AsyncSession,
    artifact_id: str,
    status: str,
    *,
    body: str | None = None,
) -> Artifact | None:
    result = await db.execute(select(Artifact).where(Artifact.id == artifact_id))
    artifact = result.scalar_one_or_none()
    if artifact is None:
        return None
    artifact.status = status
    if body is not None:
        artifact.body = body
    artifact.updated_at = _utcnow()
    await db.commit()
    await db.refresh(artifact)
    return artifact


async def rename_artifact(
    db: AsyncSession,
    artifact_id: str,
    title: str,
) -> Artifact | None:
    result = await db.execute(select(Artifact).where(Artifact.id == artifact_id))
    artifact = result.scalar_one_or_none()
    if artifact is None:
        return None
    artifact.title = title
    artifact.updated_at = _utcnow()
    await db.commit()
    await db.refresh(artifact)
    return artifact


async def set_pinned(
    db: AsyncSession,
    artifact_id: str,
    pinned: bool,
) -> Artifact | None:
    result = await db.execute(select(Artifact).where(Artifact.id == artifact_id))
    artifact = result.scalar_one_or_none()
    if artifact is None:
        return None
    artifact.pinned = pinned
    artifact.updated_at = _utcnow()
    await db.commit()
    await db.refresh(artifact)
    return artifact


async def delete_artifact(db: AsyncSession, artifact_id: str) -> bool:
    result = await db.execute(select(Artifact).where(Artifact.id == artifact_id))
    artifact = result.scalar_one_or_none()
    if artifact is None:
        return False
    await db.execute(delete(ArtifactVersion).where(ArtifactVersion.artifact_id == artifact_id))
    await db.delete(artifact)
    await db.commit()
    return True


def artifact_payload(a: Artifact) -> dict:
    meta = a.meta or {}
    return {
        "id": a.id,
        "kind": a.kind,
        "title": a.title,
        "status": a.status,
        "body": a.body,
        "url": a.url,
        "mime": a.mime,
        "session_id": a.session_id,
        "project": meta.get("project"),
        "version": a.version,
        "pinned": a.pinned,
        "created_at": a.created_at.isoformat(),
        "updated_at": a.updated_at.isoformat(),
    }
