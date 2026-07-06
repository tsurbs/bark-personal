"""Tests for persisted artifact store."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from bark.artifacts.store import (
    artifact_payload,
    create_artifact,
    delete_artifact,
    find_artifact_by_session,
    find_artifact_by_title,
    get_artifact,
    get_version,
    list_thread_artifacts,
    list_versions,
    mark_agent_read,
    reactivate_terminal_artifact,
    set_artifact_status,
    update_artifact_body,
)
from bark.db.models import Artifact, ArtifactVersion, Chat
from bark.db.session import Base


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class _InMemorySession:
    """Minimal async session backing artifact store unit tests."""

    def __init__(self) -> None:
        self.artifacts: dict[str, Artifact] = {}
        self.versions: list[ArtifactVersion] = []
        self._deleted_artifacts: set[str] = set()

    def add(self, obj: Artifact | ArtifactVersion) -> None:
        if isinstance(obj, Artifact):
            if not obj.id:
                obj.id = str(uuid.uuid4())
            self.artifacts[obj.id] = obj
        else:
            if not obj.id:
                obj.id = str(uuid.uuid4())
            self.versions.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def refresh(self, obj: Artifact) -> None:
        return None

    async def delete(self, obj: Artifact) -> None:
        self._deleted_artifacts.add(obj.id)
        self.artifacts.pop(obj.id, None)

    async def execute(self, stmt):  # noqa: ANN001
        if getattr(stmt, "is_delete", False) or stmt.__class__.__name__ == "Delete":
            table = stmt.table.name
            if table == "artifact_versions":
                crit = getattr(stmt, "_where_criteria", ())
                artifact_id = None
                for c in crit:
                    left = getattr(c, "left", None)
                    right = getattr(c, "right", None)
                    if getattr(left, "key", None) == "artifact_id":
                        artifact_id = getattr(right, "value", right)
                if artifact_id is not None:
                    self.versions = [v for v in self.versions if v.artifact_id != artifact_id]
            return MagicMock(rowcount=1)
        entity = stmt.column_descriptions[0]["entity"]
        if entity is Artifact:
            return self._execute_artifact(stmt)
        if entity is ArtifactVersion:
            return self._execute_version(stmt)
        raise AssertionError(f"unexpected query entity: {entity}")

    def _execute_artifact(self, stmt):
        artifacts = [a for aid, a in self.artifacts.items() if aid not in self._deleted_artifacts]
        where = getattr(stmt, "_where_criteria", ())
        filtered = artifacts
        title_lower: str | None = None
        session_id: str | None = None
        artifact_id: str | None = None
        chat_id: str | None = None
        thread_id: str | None = None

        for crit in where:
            left = getattr(crit, "left", None)
            right = getattr(crit, "right", None)
            key = getattr(left, "key", None)
            value = getattr(right, "value", right)
            if key == "id":
                artifact_id = value
            elif key == "chat_id":
                chat_id = value
            elif key == "thread_id":
                thread_id = value
            elif key == "session_id":
                session_id = value
            elif key is None and getattr(crit, "name", None) == "lower":
                title_lower = getattr(crit.right, "value", crit.right)

        if artifact_id is not None:
            row = self.artifacts.get(artifact_id)
            filtered = [row] if row and row.id not in self._deleted_artifacts else []
        if chat_id is not None:
            filtered = [a for a in filtered if a.chat_id == chat_id]
        if thread_id is not None:
            filtered = [a for a in filtered if a.thread_id == thread_id]
        if session_id is not None:
            filtered = [a for a in filtered if a.session_id == session_id]
        if title_lower is not None:
            filtered = [a for a in filtered if a.title.lower() == str(title_lower).lower()]

        order_by = getattr(stmt, "_order_by_clauses", ())
        if order_by:
            clause = order_by[0]
            key = getattr(getattr(clause, "element", None), "key", None)
            descending = getattr(clause, "modifier", None) is not None
            if key == "updated_at":
                filtered.sort(key=lambda a: a.updated_at, reverse=descending)
            elif key == "created_at":
                filtered.sort(key=lambda a: a.created_at, reverse=descending)

        limit = getattr(stmt, "_limit_clause", None)
        if limit is not None:
            filtered = filtered[: int(limit.value)]

        return MagicMock(
            scalar_one_or_none=MagicMock(return_value=filtered[0] if filtered else None),
            scalars=MagicMock(return_value=MagicMock(all=MagicMock(return_value=filtered))),
        )

    def _execute_version(self, stmt):
        versions = list(self.versions)
        where = getattr(stmt, "_where_criteria", ())
        artifact_id: str | None = None
        version_num: int | None = None
        for crit in where:
            left = getattr(crit, "left", None)
            right = getattr(crit, "right", None)
            key = getattr(left, "key", None)
            value = getattr(right, "value", right)
            if key == "artifact_id":
                artifact_id = value
            elif key == "version":
                version_num = value

        if artifact_id is not None:
            versions = [v for v in versions if v.artifact_id == artifact_id]
        if version_num is not None:
            versions = [v for v in versions if v.version == version_num]

        order_by = getattr(stmt, "_order_by_clauses", ())
        if order_by:
            versions.sort(key=lambda v: v.version)

        if version_num is not None:
            return MagicMock(
                scalar_one_or_none=MagicMock(return_value=versions[0] if versions else None)
            )
        return MagicMock(
            scalars=MagicMock(
                return_value=MagicMock(all=MagicMock(return_value=versions))
            )
        )


@pytest.fixture
def mem_db() -> _InMemorySession:
    return _InMemorySession()


@pytest.mark.asyncio
async def test_create_artifact_writes_version_one(mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="markdown",
        title="Notes",
        body="# Hello",
        author="agent",
    )

    assert artifact.version == 1
    assert artifact.agent_read_version == 1
    assert artifact.body == "# Hello"
    versions = await list_versions(mem_db, artifact.id)  # type: ignore[arg-type]
    assert len(versions) == 1
    assert versions[0].version == 1
    assert versions[0].body == "# Hello"
    assert versions[0].author == "agent"


@pytest.mark.asyncio
async def test_update_artifact_body_bumps_version(mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="text",
        title="Doc",
        body="v1",
        author="agent",
    )

    updated = await update_artifact_body(
        mem_db,  # type: ignore[arg-type]
        artifact.id,
        body="v2",
        author="agent",
        title="Renamed",
    )

    assert updated is not None
    assert updated.version == 2
    assert updated.body == "v2"
    assert updated.title == "Renamed"
    assert updated.agent_read_version == 2
    versions = await list_versions(mem_db, artifact.id)  # type: ignore[arg-type]
    assert [v.version for v in versions] == [1, 2]
    assert versions[1].body == "v2"


@pytest.mark.asyncio
async def test_user_update_leaves_agent_read_stale_until_marked(mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="markdown",
        title="Shared",
        body="agent draft",
        author="agent",
    )

    updated = await update_artifact_body(
        mem_db,  # type: ignore[arg-type]
        artifact.id,
        body="user edit",
        author="user",
    )

    assert updated is not None
    assert updated.version == 2
    assert updated.agent_read_version == 1

    await mark_agent_read(mem_db, artifact.id)  # type: ignore[arg-type]
    refreshed = await get_artifact(mem_db, artifact.id)  # type: ignore[arg-type]
    assert refreshed is not None
    assert refreshed.agent_read_version == 2


@pytest.mark.asyncio
async def test_find_artifact_by_title_case_insensitive(mem_db: _InMemorySession):
    older = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="text",
        title="Report",
        body="old",
        author="agent",
    )
    older.updated_at = datetime(2026, 1, 1, tzinfo=UTC).replace(tzinfo=None)
    newer = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="text",
        title="report",
        body="new",
        author="agent",
    )
    newer.updated_at = datetime(2026, 1, 2, tzinfo=UTC).replace(tzinfo=None)

    found = await find_artifact_by_title(mem_db, "chat-1", "thread-1", "REPORT")  # type: ignore[arg-type]
    assert found is not None
    assert found.id == newer.id


@pytest.mark.asyncio
async def test_find_artifact_by_session(mem_db: _InMemorySession):
    await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="terminal",
        title="Shell",
        session_id="sess-abc",
        status="live",
        author="agent",
    )

    found = await find_artifact_by_session(mem_db, "sess-abc")  # type: ignore[arg-type]
    assert found is not None
    assert found.session_id == "sess-abc"


@pytest.mark.asyncio
async def test_set_artifact_status_persists_body_without_version(mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="terminal",
        title="Shell",
        status="live",
        author="agent",
    )

    ended = await set_artifact_status(
        mem_db,  # type: ignore[arg-type]
        artifact.id,
        "ended",
        body="scrollback\nlines",
    )

    assert ended is not None
    assert ended.status == "ended"
    assert ended.body == "scrollback\nlines"
    assert ended.version == 1
    versions = await list_versions(mem_db, artifact.id)  # type: ignore[arg-type]
    assert len(versions) == 1


@pytest.mark.asyncio
async def test_delete_artifact_removes_versions(mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="file",
        title="data.csv",
        author="agent",
    )
    await update_artifact_body(
        mem_db,  # type: ignore[arg-type]
        artifact.id,
        body="row",
        author="agent",
    )

    deleted = await delete_artifact(mem_db, artifact.id)  # type: ignore[arg-type]
    assert deleted is True
    assert await get_artifact(mem_db, artifact.id) is None  # type: ignore[arg-type]
    assert await list_versions(mem_db, artifact.id) == []  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_reactivate_terminal_artifact_clears_body_and_sets_live(mem_db: _InMemorySession):
    artifact = await create_artifact(
        mem_db,  # type: ignore[arg-type]
        "chat-1",
        "thread-1",
        kind="terminal",
        title="opencode · demo",
        body="old scrollback",
        status="ended",
        session_id="old-sess",
        meta={"project": "demo"},
        author="agent",
    )

    updated = await reactivate_terminal_artifact(mem_db, artifact.id, "new-sess")  # type: ignore[arg-type]

    assert updated is not None
    assert updated.status == "live"
    assert updated.body == ""
    assert updated.session_id == "new-sess"


def test_artifact_payload_shape():
    now = _utcnow()
    artifact = Artifact(
        id="art-1",
        chat_id="chat-1",
        thread_id="thread-1",
        kind="terminal",
        title="Build",
        status="live",
        body="output",
        url="/files/x.txt",
        mime="text/plain",
        session_id="sess-1",
        version=3,
        pinned=True,
        meta={"project": "bark"},
        created_at=now,
        updated_at=now,
    )

    payload = artifact_payload(artifact)

    assert payload == {
        "id": "art-1",
        "kind": "terminal",
        "title": "Build",
        "status": "live",
        "body": "output",
        "url": "/files/x.txt",
        "mime": "text/plain",
        "session_id": "sess-1",
        "project": "bark",
        "version": 3,
        "pinned": True,
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }


@pytest.mark.asyncio
async def test_create_and_query_with_postgres():
    """Optional integration test when local Postgres is available."""
    engine = create_async_engine("postgresql+asyncpg://bark:bark@localhost:5432/bark")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    except OSError:
        pytest.skip("postgres not available")
        return

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    chat_id = str(uuid.uuid4())
    thread_id = str(uuid.uuid4())
    async with session_factory() as db:
        chat = Chat(
            id=chat_id,
            surface="telegram",
            owner_id=None,
            thread_id=thread_id,
        )
        db.add(chat)
        await db.commit()

        artifact = await create_artifact(
            db,
            chat.id,
            chat.thread_id,
            kind="markdown",
            title="Integration",
            body="hello",
            author="agent",
        )
        assert artifact.id
        loaded = await get_artifact(db, artifact.id)
        assert loaded is not None
        assert loaded.title == "Integration"
        version = await get_version(db, artifact.id, 1)
        assert version is not None
        listed = await list_thread_artifacts(db, chat.id, chat.thread_id)
        assert len(listed) == 1

        await delete_artifact(db, artifact.id)
        await db.execute(delete(Chat).where(Chat.id == chat.id))
        await db.commit()

    await engine.dispose()
