"""Web stage artifact tools — persisted thread-scoped content."""

from __future__ import annotations

from pathlib import Path

from pydantic_ai import RunContext
from sqlalchemy.ext.asyncio import AsyncSession

from bark.agent.deps import AgentDeps, StageArtifact
from bark.artifacts.store import (
    create_artifact as store_create_artifact,
)
from bark.artifacts.store import (
    find_artifact_by_title,
    get_artifact,
    list_versions,
    mark_agent_read,
    update_artifact_body,
)
from bark.db.models import Artifact, Chat
from bark.memory.store import get_or_create_chat
from bark.tools.errors import ErrorCategory, tool_error
from bark.tools.files import _files_dir_hint, resolve_workspace_file
from bark.web.routes.files import public_file_url

_HTML_KINDS = frozenset({"html", "text/html"})


def _body_looks_like_html(body: str) -> bool:
    head = body.lstrip()[:256].lower()
    return head.startswith("<!doctype html") or head.startswith("<html")


def normalize_artifact_kind(
    kind: str,
    body: str,
    mime: str | None,
) -> tuple[str, str | None]:
    """Map agent-provided kind/MIME/body to a stable stage kind."""
    normalized = kind.strip().lower()
    if normalized in _HTML_KINDS or mime == "text/html":
        return "html", mime or "text/html"
    if not normalized and _body_looks_like_html(body):
        return "html", "text/html"
    if not normalized and mime:
        return mime.split("/", 1)[0], mime
    if not normalized:
        return "content", mime
    return kind.strip(), mime


def stage_artifact_from_row(artifact: Artifact, *, updated: bool = False) -> StageArtifact:
    return StageArtifact(
        id=artifact.id,
        kind=artifact.kind,
        title=artifact.title,
        body=artifact.body,
        url=artifact.url,
        mime=artifact.mime,
        version=artifact.version,
        status=artifact.status,
        author="agent",
        updated=updated,
        session_id=artifact.session_id,
    )


async def _require_db_chat(ctx: RunContext[AgentDeps]) -> tuple[AsyncSession, Chat]:
    db = ctx.deps.db
    chat_id = ctx.deps.chat_id
    if db is None:
        raise ValueError("Database session is not available.")
    if not isinstance(chat_id, str) or not chat_id:
        raise ValueError("Web chat id is missing.")
    chat = await get_or_create_chat(db, chat_id)
    return db, chat


async def _last_version_author(db: AsyncSession, artifact: Artifact) -> str:
    versions = await list_versions(db, artifact.id)
    if versions:
        return versions[-1].author
    return "agent"


async def upsert_artifact_by_title(
    ctx: RunContext[AgentDeps],
    *,
    kind: str,
    title: str,
    body: str,
    path: str | None = None,
    url: str | None = None,
    mime: str | None = None,
    session_id: str | None = None,
    status: str = "static",
    meta: dict | None = None,
) -> tuple[Artifact, bool]:
    """Create or update a same-titled artifact of the same kind; publish StageArtifact."""
    db, chat = await _require_db_chat(ctx)
    artifact_kind, mime = normalize_artifact_kind(kind, body, mime)
    existing = await find_artifact_by_title(db, chat.id, chat.thread_id, title.strip())
    if existing is not None and existing.kind == artifact_kind:
        updated_row = await update_artifact_body(
            db,
            existing.id,
            body=body,
            author="agent",
            title=title.strip(),
        )
        if updated_row is None:
            raise RuntimeError(f"Failed to update artifact {existing.id}")
        ctx.deps.publish_artifact(stage_artifact_from_row(updated_row, updated=True))
        return updated_row, True

    row = await store_create_artifact(
        db,
        chat.id,
        chat.thread_id,
        kind=artifact_kind,
        title=title.strip(),
        body=body,
        path=path,
        url=url,
        mime=mime,
        session_id=session_id,
        status=status,
        meta=meta,
        author="agent",
    )
    ctx.deps.publish_artifact(stage_artifact_from_row(row, updated=False))
    return row, False


async def create_artifact(
    ctx: RunContext[AgentDeps],
    kind: str,
    title: str,
    body: str = "",
    path: str | None = None,
) -> str:
    """Open something in the web stage — the viewer panel beside the chat.

    Use when the user needs a dedicated space to read, scroll, copy, or export without
    filling the chat thread. Web only. Provide written content in body and/or
    something on disk in path.

    You can present arbitrary HTML: set kind to "html" with HTML in body, or pass path
    to any .html file in the workspace. The stage renders it in a sandboxed iframe with
    scripts enabled — use for reports, dashboards, charts, and interactive pages.
    """
    if not title.strip():
        raise ValueError("Title cannot be empty.")

    file_path: Path | None = None
    stored_path: str | None = None
    if path:
        settings = ctx.deps.settings
        file_path = resolve_workspace_file(settings, path)
        if file_path is None:
            listing = _files_dir_hint(settings)
            return tool_error(
                ErrorCategory.USER_FIXABLE,
                f"File not found: {path}.",
                f"{listing} Use exact path from list_files or files/ prefix.",
            )
        stored_path = path

    if not body.strip() and file_path is None:
        raise ValueError("Provide body text and/or a file path.")

    url: str | None = None
    mime: str | None = None
    if file_path is not None:
        url, mime = public_file_url(file_path, ctx.deps.settings)

    artifact, was_update = await upsert_artifact_by_title(
        ctx,
        kind=kind,
        title=title,
        body=body,
        path=stored_path,
        url=url,
        mime=mime,
    )
    if was_update:
        return (
            f"Updated artifact {artifact.id} to v{artifact.version} "
            f"({artifact.kind}: {artifact.title})"
        )
    return (
        f"Created artifact {artifact.id} v{artifact.version} "
        f"({artifact.kind}: {artifact.title})"
    )


async def update_artifact(
    ctx: RunContext[AgentDeps],
    artifact_id: str,
    body: str,
    title: str | None = None,
) -> str:
    """Update a persisted stage artifact by id."""
    db, _ = await _require_db_chat(ctx)
    updated = await update_artifact_body(
        db,
        artifact_id,
        body=body,
        author="agent",
        title=title.strip() if title else None,
    )
    if updated is None:
        return tool_error(
            ErrorCategory.USER_FIXABLE,
            f"Artifact not found: {artifact_id}",
            "Use read_artifact or check thread artifact ids in context.",
        )
    ctx.deps.publish_artifact(stage_artifact_from_row(updated, updated=True))
    label = updated.title
    return f"Updated artifact {updated.id} to v{updated.version} ({label})"


async def read_artifact(
    ctx: RunContext[AgentDeps],
    artifact_id_or_title: str,
) -> str:
    """Read the current body of a thread artifact by id or title."""
    db, chat = await _require_db_chat(ctx)
    key = artifact_id_or_title.strip()
    artifact = await get_artifact(db, key)
    if artifact is None or artifact.chat_id != chat.id or artifact.thread_id != chat.thread_id:
        artifact = await find_artifact_by_title(db, chat.id, chat.thread_id, key)
    if artifact is None:
        return tool_error(
            ErrorCategory.USER_FIXABLE,
            f"Artifact not found: {artifact_id_or_title}",
            "Check thread artifact ids in context or try the exact title.",
        )

    author = await _last_version_author(db, artifact)
    await mark_agent_read(db, artifact.id)
    header = (
        f"{artifact.title} ({artifact.kind}, v{artifact.version}, {artifact.status}; "
        f"last edited by {author})"
    )
    body = artifact.body
    if body:
        return f"{header}\n\n{body}"
    return header
