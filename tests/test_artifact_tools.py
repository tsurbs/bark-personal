"""Tests for artifact agent tools and prompt context."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import RunContext
from test_artifact_store import _InMemorySession

from bark.agent.deps import AgentDeps, StageArtifact
from bark.agent.prompts import dynamic_instructions
from bark.config import Settings
from bark.db.models import Chat
from bark.tools.artifacts import (
    create_artifact,
    normalize_artifact_kind,
    read_artifact,
    update_artifact,
)
from bark.tools.coding import save_coding_plan, start_coding_session


def _settings(tmp_path, **overrides) -> Settings:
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


def _chat() -> Chat:
    return Chat(id="chat-1", surface="web", thread_id="thread-1")


def _ctx(tmp_path, mem_db: _InMemorySession) -> RunContext[AgentDeps]:
    return RunContext(
        deps=AgentDeps(
            db=mem_db,  # type: ignore[arg-type]
            settings=_settings(tmp_path),
            surface="web",
            chat_id="chat-1",
        ),
        model=MagicMock(),
        usage=MagicMock(),
    )


@pytest.fixture
def mem_db() -> _InMemorySession:
    return _InMemorySession()


@pytest.fixture
def chat_patch():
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


@pytest.fixture
def coding_chat_patch(chat_patch):
    return chat_patch


def test_normalize_artifact_kind_html_aliases():
    kind, mime = normalize_artifact_kind("text/html", "<html></html>", None)
    assert kind == "html"
    assert mime == "text/html"


def test_normalize_artifact_kind_infers_html_from_body():
    kind, mime = normalize_artifact_kind("", "<!DOCTYPE html><html></html>", None)
    assert kind == "html"
    assert mime == "text/html"


@pytest.mark.asyncio
async def test_create_artifact_publishes_persisted_id(tmp_path, mem_db, chat_patch):
    ctx = _ctx(tmp_path, mem_db)
    result = await create_artifact(
        ctx,
        kind="markdown",
        title="Notes",
        body="# Hello",
    )
    assert "Created artifact" in result
    assert len(ctx.deps.pending_artifacts) == 1
    published = ctx.deps.pending_artifacts[0]
    assert isinstance(published, StageArtifact)
    assert published.id
    assert published.kind == "markdown"
    assert published.updated is False
    assert published.body == "# Hello"
    assert published.id in mem_db.artifacts


@pytest.mark.asyncio
async def test_create_artifact_upserts_same_title_and_kind(tmp_path, mem_db, chat_patch):
    ctx = _ctx(tmp_path, mem_db)
    first = await create_artifact(ctx, kind="markdown", title="Plan", body="v1")
    assert "Created artifact" in first
    artifact_id = ctx.deps.pending_artifacts[0].id

    ctx.deps.pending_artifacts.clear()
    second = await create_artifact(ctx, kind="markdown", title="plan", body="v2")
    assert "Updated artifact" in second
    assert artifact_id in second
    assert len(mem_db.artifacts) == 1
    published = ctx.deps.pending_artifacts[0]
    assert published.id == artifact_id
    assert published.version == 2
    assert published.updated is True


@pytest.mark.asyncio
async def test_update_artifact_bumps_version_and_publishes(tmp_path, mem_db, chat_patch):
    ctx = _ctx(tmp_path, mem_db)
    await create_artifact(ctx, kind="text", title="Doc", body="v1")
    artifact_id = ctx.deps.pending_artifacts[0].id
    ctx.deps.pending_artifacts.clear()

    result = await update_artifact(ctx, artifact_id, body="v2", title="Renamed")
    assert "Updated artifact" in result
    assert "v2" in result
    published = ctx.deps.pending_artifacts[0]
    assert published.updated is True
    assert published.version == 2
    assert published.title == "Renamed"


@pytest.mark.asyncio
async def test_update_artifact_unknown_id_returns_error(tmp_path, mem_db, chat_patch):
    ctx = _ctx(tmp_path, mem_db)
    result = await update_artifact(ctx, "missing-id", body="nope")
    assert "Artifact not found" in result
    assert not ctx.deps.pending_artifacts


@pytest.mark.asyncio
async def test_read_artifact_returns_body_and_marks_read(tmp_path, mem_db, chat_patch):
    ctx = _ctx(tmp_path, mem_db)
    await create_artifact(ctx, kind="markdown", title="Shared", body="hello")
    artifact_id = ctx.deps.pending_artifacts[0].id
    row = mem_db.artifacts[artifact_id]
    row.agent_read_version = 0

    result = await read_artifact(ctx, artifact_id)
    assert "Shared (markdown, v1, static; last edited by agent)" in result
    assert "hello" in result
    assert mem_db.artifacts[artifact_id].agent_read_version == 1


@pytest.mark.asyncio
async def test_read_artifact_by_title(tmp_path, mem_db, chat_patch):
    ctx = _ctx(tmp_path, mem_db)
    await create_artifact(ctx, kind="text", title="Lookup", body="content")
    result = await read_artifact(ctx, "lookup")
    assert "Lookup" in result
    assert "content" in result


@pytest.mark.asyncio
async def test_read_artifact_not_found(tmp_path, mem_db, chat_patch):
    ctx = _ctx(tmp_path, mem_db)
    result = await read_artifact(ctx, "missing")
    assert "Artifact not found" in result


@pytest.mark.asyncio
async def test_start_coding_session_creates_live_terminal_artifact(
    tmp_path, mem_db, coding_chat_patch
):
    from bark.coding.sessions import CodingSession

    ctx = _ctx(tmp_path, mem_db)
    fake_session = CodingSession(
        id="sess-abc",
        chat_id="chat-1",
        project="alpha",
        project_dir=tmp_path / "projects" / "alpha",
        master_fd=-1,
        process=MagicMock(poll=MagicMock(return_value=None)),
    )
    mock_mgr = MagicMock()
    mock_mgr.start = AsyncMock(return_value=fake_session)
    with patch("bark.tools.coding.coding_manager", mock_mgr):
        result = await start_coding_session(ctx, prompt="Build it", project="Alpha")
    assert "sess-abc" in result
    assert len(ctx.deps.pending_artifacts) == 1
    published = ctx.deps.pending_artifacts[0]
    assert published.kind == "terminal"
    assert published.status == "live"
    assert published.session_id == "sess-abc"
    assert published.body == ""
    assert published.id in mem_db.artifacts
    row = mem_db.artifacts[published.id]
    assert row.title == "opencode · alpha"
    assert row.meta == {"project": "alpha"}


@pytest.mark.asyncio
async def test_save_coding_plan_upserts_one_markdown_artifact(
    tmp_path, mem_db, coding_chat_patch
):
    ctx = _ctx(tmp_path, mem_db)
    first = await save_coding_plan(ctx, "my-app", "# Plan\n\nDo things.")
    assert "Saved plan" in first
    artifact_id = ctx.deps.pending_artifacts[0].id
    assert ctx.deps.pending_artifacts[0].kind == "markdown"
    assert "PLAN.md · my-app" in ctx.deps.pending_artifacts[0].title

    ctx.deps.pending_artifacts.clear()
    second = await save_coding_plan(ctx, "my-app", "# Plan\n\nRevised.")
    assert "Updated plan" in second
    assert len(mem_db.artifacts) == 1
    published = ctx.deps.pending_artifacts[0]
    assert published.id == artifact_id
    assert published.version == 2
    assert published.updated is True


@pytest.mark.asyncio
async def test_prompt_context_flags_user_edited_artifacts(tmp_path):
    deps = AgentDeps(
        db=None,
        settings=_settings(tmp_path),
        surface="web",
        chat_id="chat-1",
        thread_artifacts=[
            {
                "id": "art-1",
                "title": "Notes",
                "kind": "markdown",
                "version": 3,
                "status": "static",
                "stale": True,
            },
            {
                "id": "art-2",
                "title": "opencode · demo",
                "kind": "terminal",
                "version": 1,
                "status": "live",
                "stale": False,
            },
        ],
    )
    ctx = MagicMock()
    ctx.deps = deps

    text = await dynamic_instructions(ctx)

    assert "Thread artifacts" in text
    assert "id=art-1" in text
    assert "owner edited since you last read" in text
    assert "read_artifact" in text
    assert "id=art-2" in text
    assert "owner edited since you last read" not in text.split("id=art-2")[1].split("\n")[0]
