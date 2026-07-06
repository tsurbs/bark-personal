"""Web-only coding mode tools — plans, opencode sessions, project folders."""

from __future__ import annotations

from pathlib import Path

from pydantic_ai import RunContext
from sqlalchemy import select

from bark.agent.deps import AgentDeps
from bark.artifacts.store import create_artifact as store_create_artifact
from bark.artifacts.store import get_artifact
from bark.coding.projects import (
    ensure_project_dir,
    list_project_entries,
    project_dir,
    slugify,
    validate_mount_target,
    validate_project_name,
)
from bark.coding.sessions import CodingSession, coding_manager
from bark.coding.terminal import format_terminal_context
from bark.config import Settings
from bark.db.models import Artifact, Message
from bark.memory.store import get_or_create_chat
from bark.memory.thread_meta import derive_thread_title, get_thread_meta_map
from bark.tools.artifacts import stage_artifact_from_row, upsert_artifact_by_title
from bark.tools.errors import ErrorCategory, ToolError
from bark.web.routes.files import public_file_url


def _require_web_chat(ctx: RunContext[AgentDeps]) -> tuple[str, Settings]:
    if ctx.deps.surface != "web":
        raise ToolError(
            ErrorCategory.PERMANENT,
            "Coding tools are only available on the web surface.",
            None,
        )
    chat_id = ctx.deps.chat_id
    if not isinstance(chat_id, str) or not chat_id:
        raise ToolError(ErrorCategory.BACKEND, "Web chat id is missing.", None)
    return chat_id, ctx.deps.settings


async def _default_project_name(ctx: RunContext[AgentDeps]) -> str:
    if not ctx.deps.db:
        return "project"
    chat_id, _ = _require_web_chat(ctx)
    chat = await get_or_create_chat(ctx.deps.db, chat_id)
    meta_map = await get_thread_meta_map(ctx.deps.db, chat_id)
    meta = meta_map.get(chat.thread_id)
    if meta and meta.title:
        return slugify(meta.title)
    result = await ctx.deps.db.execute(
        select(Message)
        .where(
            Message.chat_id == chat.id,
            Message.thread_id == chat.thread_id,
            Message.role == "user",
        )
        .order_by(Message.created_at.asc())
        .limit(1)
    )
    first = result.scalar_one_or_none()
    title = derive_thread_title(first.content if first else None, chat.thread_id)
    return slugify(title)


def _workspace_relative(settings: Settings, path: Path) -> str:
    try:
        return str(path.resolve().relative_to(settings.workspace_dir.resolve()))
    except ValueError:
        return str(path)


async def save_coding_plan(
    ctx: RunContext[AgentDeps],
    project: str,
    markdown: str,
) -> str:
    """Write or update PLAN.md for a coding project and open it in the stage for review."""
    _, settings = _require_web_chat(ctx)
    if not markdown.strip():
        raise ValueError("Plan markdown cannot be empty.")
    name = validate_project_name(project or await _default_project_name(ctx))
    path = ensure_project_dir(settings, name)
    plan_path = path / "PLAN.md"
    plan_path.write_text(markdown.strip() + "\n", encoding="utf-8")

    url, mime = public_file_url(plan_path, settings)
    rel = _workspace_relative(settings, plan_path)
    title = f"PLAN.md · {name}"
    artifact, was_update = await upsert_artifact_by_title(
        ctx,
        kind="markdown",
        title=title,
        body=markdown.strip(),
        path=rel,
        url=url,
        mime=mime or "text/markdown",
        meta={"project": name},
    )
    action = "Updated" if was_update else "Saved"
    return f"{action} plan to {rel} (artifact {artifact.id} v{artifact.version})"


def project_from_terminal_artifact(artifact: Artifact) -> str:
    meta = artifact.meta or {}
    if project := meta.get("project"):
        return validate_project_name(str(project))
    prefix = "opencode · "
    if artifact.title.startswith(prefix):
        return validate_project_name(artifact.title[len(prefix) :].strip())
    raise ToolError(
        ErrorCategory.USER_FIXABLE,
        "Terminal artifact is missing a project name.",
        "Rename the artifact or start a new coding session.",
    )


async def spawn_coding_session(
    chat_id: str,
    project: str,
    prompt: str,
    *,
    settings: Settings,
) -> CodingSession:
    name = validate_project_name(project)
    path = ensure_project_dir(settings, name)
    spawn_prompt = _build_spawn_prompt(settings, path, prompt)
    return await coding_manager.start(
        chat_id,
        path,
        name,
        spawn_prompt,
        settings=settings,
    )


def _build_spawn_prompt(settings: Settings, project_path: Path, prompt: str) -> str:
    plan_path = project_path / "PLAN.md"
    parts: list[str] = []
    if plan_path.is_file():
        parts.append(
            "PLAN.md is in the current working directory. Read it and follow the plan."
        )
    if prompt.strip():
        parts.append(prompt.strip())
    return " ".join(parts)


async def start_coding_session(
    ctx: RunContext[AgentDeps],
    prompt: str = "",
    project: str = "",
) -> str:
    """Start an opencode TUI session in the content stage for the given project folder."""
    chat_id, settings = _require_web_chat(ctx)
    name = validate_project_name(project or await _default_project_name(ctx))

    try:
        session = await spawn_coding_session(
            chat_id,
            name,
            prompt,
            settings=settings,
        )
    except RuntimeError as exc:
        raise ToolError(
            ErrorCategory.BACKEND,
            str(exc),
            "Tell the user opencode is not available. Do not implement the project yourself. "
            "Docker: rebuild the image and run `opencode auth login` in the container. "
            "Host dev: install opencode or set CODING_OPENCODE_COMMAND.",
        ) from exc

    db = ctx.deps.db
    if db is not None:
        chat = await get_or_create_chat(db, chat_id)
        terminal = await store_create_artifact(
            db,
            chat.id,
            chat.thread_id,
            kind="terminal",
            title=f"opencode · {name}",
            body="",
            status="live",
            session_id=session.id,
            meta={"project": name},
            author="agent",
        )
        ctx.deps.publish_artifact(stage_artifact_from_row(terminal, updated=False))

    rel = _workspace_relative(settings, ensure_project_dir(settings, name))
    return f"Started coding session {session.id} in {rel}"


async def restart_coding_session(
    ctx: RunContext[AgentDeps],
    artifact_id: str,
    prompt: str = "",
) -> str:
    """Restart opencode on an ended terminal artifact in the same project folder."""
    chat_id, settings = _require_web_chat(ctx)
    db = ctx.deps.db
    if db is None:
        raise ToolError(ErrorCategory.BACKEND, "Database session is not available.", None)
    row = await get_artifact(db, artifact_id)
    if row is None or row.chat_id != chat_id:
        raise ToolError(
            ErrorCategory.USER_FIXABLE,
            f"Terminal artifact not found: {artifact_id}",
            None,
        )
    from bark.coding.restart import RestartTerminalError, restart_terminal_artifact

    try:
        updated = await restart_terminal_artifact(
            chat_id, row, prompt=prompt, settings=settings, db=db
        )
    except RestartTerminalError as exc:
        raise ToolError(ErrorCategory.USER_FIXABLE, exc.message, None) from exc
    ctx.deps.publish_artifact(stage_artifact_from_row(updated, updated=True))
    project = project_from_terminal_artifact(updated)
    rel = _workspace_relative(settings, ensure_project_dir(settings, project))
    return f"Restarted coding session {updated.session_id} in {rel}"


async def link_project(
    ctx: RunContext[AgentDeps],
    name: str,
    target_path: str,
) -> str:
    """Symlink a host-mounted directory into projects/ for opencode sessions."""
    _, settings = _require_web_chat(ctx)
    slug = validate_project_name(name)
    target = validate_mount_target(settings, target_path)
    link = project_dir(settings, slug)
    settings.projects_dir.mkdir(parents=True, exist_ok=True)
    if link.exists() or link.is_symlink():
        raise ToolError(
            ErrorCategory.USER_FIXABLE,
            f"Project already exists: {slug}",
            "Pick a different name or remove the existing entry.",
        )
    link.symlink_to(target, target_is_directory=target.is_dir())
    return f"Linked projects/{slug} -> {target}"


def _live_session(ctx: RunContext[AgentDeps]) -> CodingSession | None:
    chat_id, _ = _require_web_chat(ctx)
    session = coding_manager.session_for_chat(chat_id)
    if session is None or session.exit_code is not None:
        return None
    if session.process.poll() is not None:
        return None
    return session


async def read_coding_terminal(
    ctx: RunContext[AgentDeps],
    tail_lines: int = 120,
) -> str:
    """Read recent output from the live coding terminal for this chat."""
    session = _live_session(ctx)
    if session is None:
        return "No live coding session for this chat."
    text = format_terminal_context(
        coding_manager.scrollback(session.id),
        tail_lines=tail_lines,
    )
    if not text:
        return f"Terminal session {session.id} ({session.project}) is live but has no output yet."
    header = f"Terminal session {session.id} ({session.project}):\n"
    return header + text


async def send_coding_terminal(
    ctx: RunContext[AgentDeps],
    text: str,
    submit: bool = True,
) -> str:
    """Send keystrokes or a command to the live coding terminal (opencode session)."""
    _, settings = _require_web_chat(ctx)
    session = _live_session(ctx)
    if session is None:
        raise ToolError(
            ErrorCategory.USER_FIXABLE,
            "No live coding session for this chat.",
            "Start one with start_coding_session first.",
        )
    if not text:
        raise ValueError("text cannot be empty.")
    try:
        new_bytes = await coding_manager.send_text(
            session.id,
            text,
            submit=submit,
            settings=settings,
        )
    except KeyError as exc:
        raise ToolError(
            ErrorCategory.BACKEND,
            "Coding session ended before input could be sent.",
            "Start a new session with start_coding_session.",
        ) from exc
    rendered = format_terminal_context(new_bytes, tail_lines=80)
    if not rendered:
        return f"Sent input to terminal session {session.id}; no new output yet."
    return f"Sent input to terminal session {session.id}. New output:\n{rendered}"


async def list_projects(ctx: RunContext[AgentDeps]) -> str:
    """List project folders under workspace/projects and note any live session."""
    chat_id, settings = _require_web_chat(ctx)
    live = coding_manager.session_for_chat(chat_id)
    live_name = live.project if live and live.exit_code is None else None
    entries = list_project_entries(settings)
    if not entries:
        return "No projects yet. Use save_coding_plan or start_coding_session to create one."
    lines: list[str] = []
    for name, path in entries:
        kind = "symlink" if path.is_symlink() else "dir"
        marker = " [live]" if name == live_name else ""
        lines.append(f"- {name} ({kind}){marker}")
    return "\n".join(lines)
