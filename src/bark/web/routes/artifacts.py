"""Artifact REST endpoints."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from bark.artifacts.store import (
    artifact_payload,
    get_artifact,
    get_version,
    list_thread_artifacts,
    list_versions,
)
from bark.coding.restart import RestartTerminalError, restart_terminal_artifact
from bark.config import Settings, get_settings
from bark.db.session import get_db
from bark.memory.store import get_or_create_chat
from bark.web.auth import SessionPayload, require_session

router = APIRouter(tags=["artifacts"])


class ArtifactListResponse(BaseModel):
    items: list[dict]


class VersionSummary(BaseModel):
    version: int
    author: str
    created_at: datetime


class ArtifactDetailResponse(BaseModel):
    artifact: dict
    versions: list[VersionSummary]


class VersionDetailResponse(BaseModel):
    version: int
    author: str
    created_at: datetime
    body: str


class RestartTerminalBody(BaseModel):
    prompt: str = ""


class RestartTerminalResponse(BaseModel):
    artifact: dict


def _session_dep(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> SessionPayload:
    return require_session(request, settings.web_session_secret)


async def _artifact_for_session(
    db: AsyncSession,
    chat_id: str,
    artifact_id: str,
):
    row = await get_artifact(db, artifact_id)
    if row is None or row.chat_id != chat_id:
        return None
    return row


@router.get("/threads/{thread_id}/artifacts", response_model=ArtifactListResponse)
async def list_thread_artifacts_route(
    thread_id: str,
    db: AsyncSession = Depends(get_db),
    session: SessionPayload = Depends(_session_dep),
) -> ArtifactListResponse:
    chat = await get_or_create_chat(db, session.chat_id)
    rows = await list_thread_artifacts(db, chat.id, thread_id)
    return ArtifactListResponse(items=[artifact_payload(a) for a in rows])


@router.get("/artifacts/{artifact_id}", response_model=ArtifactDetailResponse)
async def get_artifact_route(
    artifact_id: str,
    db: AsyncSession = Depends(get_db),
    session: SessionPayload = Depends(_session_dep),
) -> ArtifactDetailResponse:
    row = await _artifact_for_session(db, session.chat_id, artifact_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Artifact not found")
    versions = await list_versions(db, artifact_id)
    return ArtifactDetailResponse(
        artifact=artifact_payload(row),
        versions=[
            VersionSummary(version=v.version, author=v.author, created_at=v.created_at)
            for v in versions
        ],
    )


@router.get(
    "/artifacts/{artifact_id}/versions/{version}",
    response_model=VersionDetailResponse,
)
async def get_artifact_version_route(
    artifact_id: str,
    version: int,
    db: AsyncSession = Depends(get_db),
    session: SessionPayload = Depends(_session_dep),
) -> VersionDetailResponse:
    row = await _artifact_for_session(db, session.chat_id, artifact_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Artifact not found")
    ver = await get_version(db, artifact_id, version)
    if ver is None:
        raise HTTPException(status_code=404, detail="Version not found")
    return VersionDetailResponse(
        version=ver.version,
        author=ver.author,
        created_at=ver.created_at,
        body=ver.body,
    )


@router.post("/artifacts/{artifact_id}/restart", response_model=RestartTerminalResponse)
async def restart_terminal_artifact_route(
    artifact_id: str,
    body: RestartTerminalBody,
    db: AsyncSession = Depends(get_db),
    session: SessionPayload = Depends(_session_dep),
    settings: Settings = Depends(get_settings),
) -> RestartTerminalResponse:
    row = await _artifact_for_session(db, session.chat_id, artifact_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Artifact not found")
    try:
        updated = await restart_terminal_artifact(
            session.chat_id,
            row,
            prompt=body.prompt,
            settings=settings,
            db=db,
        )
    except RestartTerminalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    from bark.web.ws import manager

    await manager.emit(
        session.chat_id,
        "artifact.updated",
        artifact=artifact_payload(updated),
        author="user",
        message_id=None,
        turn_id=None,
        thread_id=updated.thread_id,
    )
    return RestartTerminalResponse(artifact=artifact_payload(updated))
