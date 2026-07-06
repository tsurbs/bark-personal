"""Tests for web message metadata persistence."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from bark.agent.deps import StageArtifact
from bark.db.models import Chat, Message
from bark.web.message_meta import (
    append_message_attachments,
    artifact_ref_from_stage,
    save_artifact_message,
    web_meta_for_api,
)


@pytest.mark.asyncio
async def test_save_artifact_message_persists_artifact_ref(monkeypatch):
    chat = Chat(id="chat-1", surface="web", owner_id="owner", thread_id="thread-1")
    captured: list[Message] = []
    db = AsyncMock()

    def capture_add(obj: Message) -> None:
        captured.append(obj)
        if obj.id is None:
            obj.id = "artifact-msg-1"

    db.add = capture_add
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    monkeypatch.setattr(
        "bark.memory.store.get_active_leaf_id",
        AsyncMock(return_value="prev-leaf"),
    )
    monkeypatch.setattr(
        "bark.memory.store.set_active_leaf",
        AsyncMock(),
    )

    artifact = StageArtifact(
        id="art-123",
        kind="markdown",
        title="Report",
        body="# Hello",
        version=2,
    )
    await save_artifact_message(db, chat, artifact)

    assert len(captured) == 1
    msg = captured[0]
    assert msg.role == "assistant"
    assert msg.content == "Report"
    assert msg.thread_id == "thread-1"
    assert msg.parent_id == "prev-leaf"
    assert msg.web_meta == {"artifact_ref": artifact_ref_from_stage(artifact)}


@pytest.mark.asyncio
async def test_append_message_attachments_merges():
    msg = Message(
        id="m1",
        chat_id="chat-1",
        thread_id="thread-1",
        role="assistant",
        content="Here you go",
        web_meta={"attachments": [{"url": "/files/a.png", "name": "a.png", "mime": "image/png"}]},
    )
    db = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    await append_message_attachments(
        db,
        msg,
        [{"url": "/files/b.pdf", "name": "b.pdf", "mime": "application/pdf"}],
    )

    attachments = msg.web_meta["attachments"]
    assert len(attachments) == 2
    assert attachments[1]["name"] == "b.pdf"


def test_web_meta_for_api_roundtrip():
    stage, attachments, artifact_ref, llm_debug = web_meta_for_api(
        {
            "stage": {
                "kind": "html",
                "title": "Page",
                "body": "<p>Hi</p>",
                "url": None,
                "mime": "text/html",
            },
            "attachments": [{"url": "/files/x.txt", "name": "x.txt", "mime": "text/plain"}],
            "artifact_ref": {
                "artifact_id": "art-1",
                "version": 2,
                "kind": "markdown",
                "title": "Notes",
            },
            "llm_debug": {
                "calls": [{"kind": "response", "model_name": "test/model", "index": 1}],
            },
        }
    )
    assert stage is not None
    assert stage["title"] == "Page"
    assert attachments is not None
    assert attachments[0]["name"] == "x.txt"
    assert artifact_ref is not None
    assert artifact_ref["artifact_id"] == "art-1"
    assert artifact_ref["version"] == 2
    assert llm_debug is not None
    assert llm_debug["calls"][0]["model_name"] == "test/model"


def test_web_meta_for_api_empty():
    stage, attachments, artifact_ref, llm_debug = web_meta_for_api(None)
    assert stage is None
    assert attachments is None
    assert artifact_ref is None
    assert llm_debug is None
