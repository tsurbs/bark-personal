"""Tests for Google Workspace tools."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools import google_tools


def _settings() -> Settings:
    return Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        GOOGLE_CLIENT_ID="id",
        GOOGLE_CLIENT_SECRET="secret",
        GOOGLE_REFRESH_TOKEN="refresh",
    )


def _ctx() -> MagicMock:
    ctx = MagicMock(spec=RunContext)
    ctx.deps = AgentDeps(db=None, settings=_settings())
    return ctx


def test_extract_doc_text():
    doc = {
        "body": {
            "content": [
                {
                    "paragraph": {
                        "elements": [
                            {"textRun": {"content": "Hello "}},
                            {"textRun": {"content": "world\n"}},
                        ]
                    }
                }
            ]
        }
    }
    assert google_tools._extract_doc_text(doc) == "Hello world\n"


def test_doc_end_index():
    doc = {"body": {"content": [{"endIndex": 42}]}}
    assert google_tools._doc_end_index(doc) == 41


def test_decode_gmail_body_single_part():
    import base64

    body = "Hello inbox"
    encoded = base64.urlsafe_b64encode(body.encode()).decode()
    payload = {"body": {"data": encoded}}
    assert google_tools._decode_gmail_body(payload) == body


@pytest.mark.asyncio
async def test_read_google_doc_no_credentials():
    ctx = _ctx()
    with patch("bark.tools.google_tools._service", return_value=None):
        result = await google_tools.read_google_doc(ctx, "doc-id")
    assert "not configured" in result.lower()


@pytest.mark.asyncio
async def test_append_google_doc():
    ctx = _ctx()
    mock_service = MagicMock()
    mock_docs = MagicMock()
    mock_service.documents.return_value = mock_docs
    mock_docs.get.return_value.execute.return_value = {
        "body": {"content": [{"endIndex": 10}]}
    }
    mock_docs.batchUpdate.return_value.execute.return_value = {}

    with patch("bark.tools.google_tools._service", return_value=mock_service):
        result = await google_tools.append_google_doc(ctx, "doc-1", "more text")

    assert "Appended" in result
    batch_body = mock_docs.batchUpdate.call_args.kwargs["body"]
    assert batch_body["requests"][0]["insertText"]["text"] == "more text"


@pytest.mark.asyncio
async def test_create_google_sheet():
    ctx = _ctx()
    mock_service = MagicMock()
    mock_sheets = MagicMock()
    mock_service.spreadsheets.return_value = mock_sheets
    mock_sheets.create.return_value.execute.return_value = {
        "spreadsheetId": "sheet-123",
        "spreadsheetUrl": "https://docs.google.com/spreadsheets/d/sheet-123",
    }

    with patch("bark.tools.google_tools._service", return_value=mock_service):
        result = await google_tools.create_google_sheet(ctx, "Budget")

    assert "sheet-123" in result
    mock_sheets.create.assert_called_once()


@pytest.mark.asyncio
async def test_create_google_doc_with_content():
    ctx = _ctx()
    mock_service = MagicMock()
    mock_docs = MagicMock()
    mock_service.documents.return_value = mock_docs
    mock_docs.create.return_value.execute.return_value = {
        "body": {"content": [{"endIndex": 1}]},
        "documentId": "doc-99",
    }
    mock_docs.batchUpdate.return_value.execute.return_value = {}

    with patch("bark.tools.google_tools._service", return_value=mock_service):
        result = await google_tools.create_google_doc(ctx, "Notes", content="Hello doc")

    assert "doc-99" in result
    assert "with content" in result
    mock_docs.batchUpdate.assert_called_once()


@pytest.mark.asyncio
async def test_gmail_compose_send_delegates():
    ctx = _ctx()
    ctx.deps.approval_manager = MagicMock()
    ctx.deps.chat_id = 1
    ctx.deps.approval_manager.request_approval = AsyncMock(return_value=False)

    with patch("bark.tools.google_tools._service", return_value=MagicMock()):
        result = await google_tools.gmail_compose(
            ctx, mode="send", to="a@b.com", subject="Hi", body="Body"
        )
    assert result == "Email send denied."


@pytest.mark.asyncio
async def test_edit_google_doc_append_delegates():
    ctx = _ctx()
    mock_service = MagicMock()
    mock_docs = MagicMock()
    mock_service.documents.return_value = mock_docs
    mock_docs.get.return_value.execute.return_value = {
        "body": {"content": [{"endIndex": 10}]}
    }
    mock_docs.batchUpdate.return_value.execute.return_value = {}

    with patch("bark.tools.google_tools._service", return_value=mock_service):
        result = await google_tools.edit_google_doc(
            ctx, action="append", document_id="doc-1", text="more"
        )

    assert "Appended" in result


@pytest.mark.asyncio
async def test_send_gmail_denied_without_approval():
    ctx = _ctx()
    mock_service = MagicMock()
    with patch("bark.tools.google_tools._service", return_value=mock_service):
        result = await google_tools.send_gmail(ctx, "a@b.com", "Hi", "Body")
    assert result == "Email send denied."


@pytest.mark.asyncio
async def test_delete_drive_file_requires_approval():
    ctx = _ctx()
    ctx.deps.approval_manager = MagicMock()
    ctx.deps.chat_id = 1
    ctx.deps.approval_manager.request_approval = AsyncMock(return_value=False)

    mock_service = MagicMock()
    with patch("bark.tools.google_tools._service", return_value=mock_service):
        result = await google_tools.delete_drive_file(ctx, "file-1")

    assert result == "Delete denied."
    mock_service.files.return_value.delete.assert_not_called()
