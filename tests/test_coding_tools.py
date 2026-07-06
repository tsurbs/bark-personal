"""Tests for coding mode agent tools and project helpers."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import RunContext
from test_artifact_store import _InMemorySession

from bark.agent.deps import AgentDeps, StageArtifact
from bark.coding.projects import (
    ensure_project_dir,
    project_dir,
    slugify,
    validate_mount_target,
    validate_project_name,
)
from bark.coding.sessions import CodingSession, CodingSessionManager
from bark.config import Settings
from bark.db.models import Chat
from bark.tools.coding import (
    link_project,
    list_projects,
    read_coding_terminal,
    restart_coding_session,
    save_coding_plan,
    send_coding_terminal,
    start_coding_session,
)
from bark.tools.errors import ErrorCategory, ToolError


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = {
        "TELEGRAM_BOT_TOKEN": "token",
        "OWNER_TELEGRAM_ID": 1,
        "OPENROUTER_API_KEY": "key",
        "DATABASE_URL": "postgresql+asyncpg://bark:bark@localhost/bark",
        "WEB_ENABLED": True,
        "WEB_SESSION_SECRET": "secret",
        "WEB_PAIRING_CODE": "TESTCODE",
        "WORKSPACE_DIR": str(tmp_path),
    }
    base.update(overrides)
    return Settings(**base)


def _web_ctx(
    tmp_path: Path,
    mem_db: _InMemorySession | None = None,
    **settings_overrides,
) -> MagicMock:
    ctx = MagicMock(spec=RunContext)
    ctx.deps = AgentDeps(
        db=mem_db,  # type: ignore[arg-type]
        settings=_settings(tmp_path, **settings_overrides),
        surface="web",
        chat_id="chat-1",
    )
    return ctx


def _chat() -> Chat:
    return Chat(id="chat-1", surface="web", thread_id="thread-1")


@pytest.fixture
def mem_db() -> _InMemorySession:
    return _InMemorySession()


@pytest.fixture
def coding_chat_patch():
    chat = _chat()
    with (
        patch(
            "bark.tools.artifacts.get_or_create_chat",
            new=AsyncMock(return_value=chat),
        ),
        patch(
            "bark.tools.coding.get_or_create_chat",
            new=AsyncMock(return_value=chat),
        ),
    ):
        yield


def test_slugify_normalizes_names():
    assert slugify("My Cool Project!") == "my-cool-project"
    assert slugify("  ") == "project"


def test_project_dir_under_projects_tree(tmp_path):
    settings = _settings(tmp_path)
    path = project_dir(settings, "Hello World")
    assert path == tmp_path / "projects" / "hello-world"


def test_ensure_project_dir_creates_directory(tmp_path):
    settings = _settings(tmp_path)
    path = ensure_project_dir(settings, "alpha")
    assert path.is_dir()
    assert path == tmp_path / "projects" / "alpha"


def test_validate_project_name_slugifies_input():
    assert validate_project_name("My App") == "my-app"
    assert validate_project_name(".") == "project"


def test_validate_mount_target_requires_roots(tmp_path):
    settings = _settings(tmp_path, CODING_MOUNT_ROOTS=[])
    with pytest.raises(ToolError) as exc_info:
        validate_mount_target(settings, str(tmp_path))
    assert "No mount roots configured" in str(exc_info.value)


def test_validate_mount_target_rejects_outside_roots(tmp_path):
    mount = tmp_path / "host"
    mount.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    settings = _settings(tmp_path, CODING_MOUNT_ROOTS=[str(mount)])
    with pytest.raises(ToolError) as exc_info:
        validate_mount_target(settings, str(outside))
    assert "mount root" in str(exc_info.value.message)


def test_validate_mount_target_accepts_under_root(tmp_path):
    mount = tmp_path / "host"
    target = mount / "repo"
    target.mkdir(parents=True)
    settings = _settings(tmp_path, CODING_MOUNT_ROOTS=[str(mount)])
    resolved = validate_mount_target(settings, str(target))
    assert resolved == target.resolve()


@pytest.mark.asyncio
async def test_save_coding_plan_writes_file_and_publishes_artifact(
    tmp_path, mem_db, coding_chat_patch
):
    ctx = _web_ctx(tmp_path, mem_db)
    result = await save_coding_plan(ctx, "my-app", "# Plan\n\nDo things.")
    plan_path = tmp_path / "projects" / "my-app" / "PLAN.md"
    assert plan_path.is_file()
    assert plan_path.read_text(encoding="utf-8") == "# Plan\n\nDo things.\n"
    assert len(ctx.deps.pending_artifacts) == 1
    artifact = ctx.deps.pending_artifacts[0]
    assert isinstance(artifact, StageArtifact)
    assert artifact.kind == "markdown"
    assert "PLAN.md · my-app" in artifact.title
    assert artifact.id in mem_db.artifacts
    assert "projects/my-app/PLAN.md" in result


@pytest.mark.asyncio
async def test_save_coding_plan_rejects_empty_markdown(tmp_path):
    ctx = _web_ctx(tmp_path)
    with pytest.raises(ValueError, match="empty"):
        await save_coding_plan(ctx, "my-app", "   ")


@pytest.mark.asyncio
async def test_save_coding_plan_requires_web_surface(tmp_path):
    ctx = _web_ctx(tmp_path)
    ctx.deps.surface = "telegram"
    with pytest.raises(ToolError) as exc_info:
        await save_coding_plan(ctx, "my-app", "# Plan")
    assert exc_info.value.category == ErrorCategory.PERMANENT


@pytest.mark.asyncio
async def test_link_project_creates_symlink(tmp_path):
    mount = tmp_path / "host"
    target = mount / "repo"
    target.mkdir(parents=True)
    ctx = _web_ctx(tmp_path, CODING_MOUNT_ROOTS=[str(mount)])
    result = await link_project(ctx, "linked-repo", str(target))
    link = tmp_path / "projects" / "linked-repo"
    assert link.is_symlink()
    assert link.resolve() == target.resolve()
    assert "Linked projects/linked-repo" in result


@pytest.mark.asyncio
async def test_link_project_rejects_existing_entry(tmp_path):
    mount = tmp_path / "host"
    target = mount / "repo"
    target.mkdir(parents=True)
    existing = tmp_path / "projects" / "linked-repo"
    existing.mkdir(parents=True)
    ctx = _web_ctx(tmp_path, CODING_MOUNT_ROOTS=[str(mount)])
    with pytest.raises(ToolError) as exc_info:
        await link_project(ctx, "linked-repo", str(target))
    assert exc_info.value.category == ErrorCategory.USER_FIXABLE


@pytest.mark.asyncio
async def test_list_projects_empty(tmp_path):
    ctx = _web_ctx(tmp_path)
    result = await list_projects(ctx)
    assert "No projects yet" in result


@pytest.mark.asyncio
async def test_list_projects_marks_live_session(tmp_path):
    ensure_project_dir(_settings(tmp_path), "alpha")
    ctx = _web_ctx(tmp_path)
    fake_session = CodingSession(
        id="sess-1",
        chat_id="chat-1",
        project="alpha",
        project_dir=tmp_path / "projects" / "alpha",
        master_fd=-1,
        process=MagicMock(poll=MagicMock(return_value=None)),
    )
    with patch("bark.tools.coding.coding_manager") as mock_mgr:
        mock_mgr.session_for_chat.return_value = fake_session
        result = await list_projects(ctx)
    assert "alpha (dir) [live]" in result


@pytest.mark.asyncio
async def test_start_coding_session_publishes_terminal_artifact(
    tmp_path, mem_db, coding_chat_patch
):
    ctx = _web_ctx(tmp_path, mem_db)
    fake_session = CodingSession(
        id="sess-abc",
        chat_id="chat-1",
        project="alpha",
        project_dir=tmp_path / "projects" / "alpha",
        master_fd=-1,
        process=MagicMock(poll=MagicMock(return_value=None)),
    )
    mock_mgr = MagicMock(spec=CodingSessionManager)
    mock_mgr.start = AsyncMock(return_value=fake_session)
    with patch("bark.tools.coding.coding_manager", mock_mgr):
        result = await start_coding_session(ctx, prompt="Build it", project="Alpha")
    mock_mgr.start.assert_awaited_once()
    assert len(ctx.deps.pending_artifacts) == 1
    artifact = ctx.deps.pending_artifacts[0]
    assert artifact.kind == "terminal"
    assert artifact.session_id == "sess-abc"
    assert artifact.body == ""
    assert artifact.id in mem_db.artifacts
    assert "sess-abc" in result
    assert "projects/alpha" in result


@pytest.mark.asyncio
async def test_restart_coding_session_reactivates_artifact(tmp_path, mem_db, coding_chat_patch):
    from bark.artifacts.store import create_artifact, get_artifact

    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="terminal",
        title="opencode · alpha",
        body="ended output",
        status="ended",
        session_id="old-sess",
        meta={"project": "alpha"},
        author="agent",
    )
    ctx = _web_ctx(tmp_path, mem_db)
    fake_session = CodingSession(
        id="sess-new",
        chat_id="chat-1",
        project="alpha",
        project_dir=tmp_path / "projects" / "alpha",
        master_fd=-1,
        process=MagicMock(poll=MagicMock(return_value=None)),
    )
    mock_mgr = MagicMock(spec=CodingSessionManager)
    mock_mgr.start = AsyncMock(return_value=fake_session)
    mock_mgr.session_for_chat.return_value = None
    with patch(
        "bark.coding.restart.spawn_coding_session",
        AsyncMock(return_value=fake_session),
    ):
        result = await restart_coding_session(ctx, artifact.id)
    refreshed = await get_artifact(mem_db, artifact.id)  # type: ignore[arg-type]
    assert refreshed is not None
    assert refreshed.status == "live"
    assert refreshed.session_id == "sess-new"
    assert refreshed.body == ""
    assert len(ctx.deps.pending_artifacts) == 1
    assert ctx.deps.pending_artifacts[0].updated is True
    assert "sess-new" in result


@pytest.mark.asyncio
async def test_start_coding_session_opencode_missing_raises_backend_error(tmp_path):
    ctx = _web_ctx(tmp_path)
    mock_mgr = MagicMock(spec=CodingSessionManager)
    mock_mgr.start = AsyncMock(
        side_effect=RuntimeError(
            "Failed to start opencode: [Errno 2] No such file or directory: 'opencode'"
        )
    )
    with patch("bark.tools.coding.coding_manager", mock_mgr):
        with pytest.raises(ToolError) as exc_info:
            await start_coding_session(ctx, prompt="Build it", project="alpha")
    assert exc_info.value.category == ErrorCategory.BACKEND
    assert "opencode" in str(exc_info.value)
    assert "Do not implement the project yourself" in exc_info.value.hint
    assert not ctx.deps.pending_artifacts


@pytest.mark.asyncio
async def test_read_coding_terminal_returns_output(tmp_path):
    ctx = _web_ctx(tmp_path)
    fake_session = CodingSession(
        id="sess-read",
        chat_id="chat-1",
        project="alpha",
        project_dir=tmp_path / "projects" / "alpha",
        master_fd=-1,
        process=MagicMock(poll=MagicMock(return_value=None)),
    )
    fake_session.scrollback.extend(b"hello terminal\n")
    mock_mgr = MagicMock(spec=CodingSessionManager)
    mock_mgr.session_for_chat.return_value = fake_session
    mock_mgr.scrollback.return_value = bytes(fake_session.scrollback)
    with patch("bark.tools.coding.coding_manager", mock_mgr):
        result = await read_coding_terminal(ctx)
    assert "hello terminal" in result
    assert "sess-read" in result


@pytest.mark.asyncio
async def test_send_coding_terminal_writes_and_returns_output(tmp_path):
    ctx = _web_ctx(tmp_path)
    fake_session = CodingSession(
        id="sess-send",
        chat_id="chat-1",
        project="alpha",
        project_dir=tmp_path / "projects" / "alpha",
        master_fd=-1,
        process=MagicMock(poll=MagicMock(return_value=None)),
    )
    mock_mgr = MagicMock(spec=CodingSessionManager)
    mock_mgr.session_for_chat.return_value = fake_session
    mock_mgr.send_text = AsyncMock(return_value=b"done\n")
    with patch("bark.tools.coding.coding_manager", mock_mgr):
        result = await send_coding_terminal(ctx, "build now")
    mock_mgr.send_text.assert_awaited_once()
    assert "done" in result
    assert "sess-send" in result
