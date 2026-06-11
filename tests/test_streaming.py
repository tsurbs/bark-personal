from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter

from bark.telegram.streaming import _is_message_not_modified, stream_agent_reply
from bark.tools.types import InlineButton, InlineKeyboardLayout


def test_is_message_not_modified():
    exc = TelegramBadRequest(method=MagicMock(), message="Bad Request: message is not modified")
    assert _is_message_not_modified(exc) is True


def _patch_stream_helpers(monkeypatch, *, split_side_effect=None):
    monkeypatch.setattr(
        "bark.telegram.streaming.markdown_to_telegram_html",
        lambda text: text,
    )
    if split_side_effect is not None:
        monkeypatch.setattr(
            "bark.telegram.streaming.split_message",
            split_side_effect,
        )
    else:
        monkeypatch.setattr(
            "bark.telegram.streaming.split_message",
            lambda text: [text],
        )


@pytest.mark.asyncio
async def test_stream_agent_reply_no_duplicate_when_draft_already_final(monkeypatch):
    """Must not send a second message when the streamed draft already shows the reply."""
    bot = AsyncMock()
    draft_msg = MagicMock()
    draft_msg.message_id = 42
    bot.send_message.return_value = draft_msg

    final_text = "Hello there"
    edit_calls: list[str] = []

    async def fake_stream(*_args, **_kwargs):
        on_text = _kwargs.get("on_text")
        if on_text:
            await on_text(final_text)
        return final_text, [], None

    async def track_edit(html_text: str, **kwargs):
        edit_calls.append(html_text)

    monkeypatch.setattr("bark.telegram.streaming.stream_agent_turn", fake_stream)
    _patch_stream_helpers(monkeypatch)
    loop = MagicMock()
    loop.time.side_effect = [0.0, 2.0, 4.0, 6.0]
    monkeypatch.setattr(
        "bark.telegram.streaming.asyncio.get_running_loop",
        lambda: loop,
    )
    bot.edit_message_text.side_effect = track_edit

    await stream_agent_reply(
        bot,
        chat_id=1,
        agent=MagicMock(),
        deps=MagicMock(),
        user_prompt="hi",
    )

    assert bot.send_message.await_count == 1
    assert edit_calls == ["Hello there"]


@pytest.mark.asyncio
async def test_stream_agent_reply_not_modified_does_not_fallback_to_send(monkeypatch):
    """Telegram 'message is not modified' on final edit must not trigger send_message."""
    bot = AsyncMock()
    draft_msg = MagicMock()
    draft_msg.message_id = 42
    bot.send_message.return_value = draft_msg

    final_text = "Hello there"

    async def fake_stream(*_args, **_kwargs):
        return final_text, [], None

    not_modified = TelegramBadRequest(
        method=MagicMock(),
        message="Bad Request: message is not modified",
    )
    bot.edit_message_text.side_effect = not_modified

    monkeypatch.setattr("bark.telegram.streaming.stream_agent_turn", fake_stream)
    _patch_stream_helpers(monkeypatch)

    await stream_agent_reply(
        bot,
        chat_id=1,
        agent=MagicMock(),
        deps=MagicMock(),
        user_prompt="hi",
    )

    assert bot.send_message.await_count == 1


@pytest.mark.asyncio
async def test_stream_agent_reply_attaches_keyboard_on_final_edit(monkeypatch):
    bot = AsyncMock()
    draft_msg = MagicMock()
    draft_msg.message_id = 42
    bot.send_message.return_value = draft_msg

    final_text = "Pick one"
    keyboard = InlineKeyboardLayout(rows=[[InlineButton(text="A", data="a")]])

    async def fake_stream(*_args, **_kwargs):
        return final_text, [], keyboard

    monkeypatch.setattr("bark.telegram.streaming.stream_agent_turn", fake_stream)
    _patch_stream_helpers(monkeypatch)

    await stream_agent_reply(
        bot,
        chat_id=1,
        agent=MagicMock(),
        deps=MagicMock(),
        user_prompt="hi",
    )

    bot.edit_message_text.assert_awaited()
    kwargs = bot.edit_message_text.await_args.kwargs
    assert kwargs["reply_markup"] is not None
    assert kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "ui:a"


@pytest.mark.asyncio
async def test_final_edit_retry_after_then_success(monkeypatch):
    bot = AsyncMock()
    draft_msg = MagicMock()
    draft_msg.message_id = 42
    bot.send_message.return_value = draft_msg

    final_text = "Done."

    async def fake_stream(*_args, **_kwargs):
        return final_text, [], None

    retry_after = TelegramRetryAfter(method=MagicMock(), message="Retry", retry_after=0.01)
    bot.edit_message_text.side_effect = [retry_after, None]

    monkeypatch.setattr("bark.telegram.streaming.stream_agent_turn", fake_stream)
    _patch_stream_helpers(monkeypatch)

    with patch("bark.telegram.streaming.asyncio.sleep", new_callable=AsyncMock) as sleep_mock:
        await stream_agent_reply(
            bot,
            chat_id=1,
            agent=MagicMock(),
            deps=MagicMock(),
            user_prompt="hi",
        )

    sleep_mock.assert_awaited_once_with(0.01)
    assert bot.edit_message_text.await_count == 2
    assert bot.send_message.await_count == 1


@pytest.mark.asyncio
async def test_final_edit_parse_error_falls_back_to_plain_draft_edit(monkeypatch):
    bot = AsyncMock()
    draft_msg = MagicMock()
    draft_msg.message_id = 42
    bot.send_message.return_value = draft_msg

    final_text = "Hello <broken"

    async def fake_stream(*_args, **_kwargs):
        on_text = _kwargs.get("on_text")
        if on_text:
            await on_text("partial")
        return final_text, [], None

    parse_error = TelegramBadRequest(
        method=MagicMock(),
        message="Bad Request: can't parse entities",
    )

    async def edit_side_effect(text: str, **kwargs):
        if kwargs.get("parse_mode") == "HTML":
            raise parse_error

    bot.edit_message_text.side_effect = edit_side_effect

    monkeypatch.setattr("bark.telegram.streaming.stream_agent_turn", fake_stream)
    _patch_stream_helpers(monkeypatch)
    loop = MagicMock()
    loop.time.side_effect = [0.0, 2.0, 4.0, 6.0]
    monkeypatch.setattr(
        "bark.telegram.streaming.asyncio.get_running_loop",
        lambda: loop,
    )

    await stream_agent_reply(
        bot,
        chat_id=1,
        agent=MagicMock(),
        deps=MagicMock(),
        user_prompt="hi",
    )

    assert bot.send_message.await_count == 1
    plain_edits = [
        call
        for call in bot.edit_message_text.await_args_list
        if call.kwargs.get("parse_mode") != "HTML"
    ]
    assert len(plain_edits) == 1
    assert plain_edits[0].args[0] == final_text
    assert plain_edits[0].kwargs["message_id"] == draft_msg.message_id


@pytest.mark.asyncio
async def test_extra_chunk_parse_error_falls_back_and_continues(monkeypatch):
    bot = AsyncMock()
    draft_msg = MagicMock()
    draft_msg.message_id = 42
    bot.send_message.return_value = draft_msg

    final_text = "part one part two part three"
    chunks = ["chunk-html-1", "chunk-html-2", "chunk-html-3"]
    plain_chunks = ["chunk-plain-1", "chunk-plain-2", "chunk-plain-3"]

    async def fake_stream(*_args, **_kwargs):
        return final_text, [], None

    parse_error = TelegramBadRequest(
        method=MagicMock(),
        message="Bad Request: can't parse entities",
    )
    send_calls: list[dict] = []
    send_attempt = {"n": 0}

    async def send_side_effect(chat_id, text, **kwargs):
        send_attempt["n"] += 1
        send_calls.append({"text": text, "parse_mode": kwargs.get("parse_mode")})
        if send_attempt["n"] == 1:
            return draft_msg
        if text == "chunk-html-2" and kwargs.get("parse_mode") == "HTML":
            raise parse_error

    bot.send_message.side_effect = send_side_effect

    call_count = {"n": 0}

    def split_message_mock(text):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return chunks
        return plain_chunks

    monkeypatch.setattr("bark.telegram.streaming.stream_agent_turn", fake_stream)
    monkeypatch.setattr(
        "bark.telegram.streaming.markdown_to_telegram_html",
        lambda text: text,
    )
    monkeypatch.setattr(
        "bark.telegram.streaming.split_message",
        split_message_mock,
    )

    await stream_agent_reply(
        bot,
        chat_id=1,
        agent=MagicMock(),
        deps=MagicMock(),
        user_prompt="hi",
    )

    extra_sends = send_calls[1:]
    extra_texts = [call["text"] for call in extra_sends]
    assert "chunk-plain-2" in extra_texts
    assert "chunk-html-3" in extra_texts
    plain_fallback = next(c for c in extra_sends if c["text"] == "chunk-plain-2")
    assert plain_fallback["parse_mode"] is None
    html_chunk_three = next(c for c in extra_sends if c["text"] == "chunk-html-3")
    assert html_chunk_three["parse_mode"] == "HTML"


@pytest.mark.asyncio
async def test_safe_edit_bounded_retry_after(monkeypatch):
    bot = AsyncMock()
    draft_msg = MagicMock()
    draft_msg.message_id = 42
    bot.send_message.return_value = draft_msg

    final_text = "Hello"

    async def fake_stream(*_args, **_kwargs):
        on_text = _kwargs.get("on_text")
        if on_text:
            await on_text(final_text)
        return final_text, [], None

    retry_after = TelegramRetryAfter(method=MagicMock(), message="Retry", retry_after=0.01)
    edit_calls = {"n": 0}

    async def edit_side_effect(*_args, **_kwargs):
        edit_calls["n"] += 1
        if edit_calls["n"] <= 2:
            raise retry_after

    bot.edit_message_text.side_effect = edit_side_effect

    monkeypatch.setattr("bark.telegram.streaming.stream_agent_turn", fake_stream)
    _patch_stream_helpers(monkeypatch)
    loop = MagicMock()
    loop.time.side_effect = [0.0, 2.0, 4.0, 6.0]
    monkeypatch.setattr(
        "bark.telegram.streaming.asyncio.get_running_loop",
        lambda: loop,
    )

    with patch("bark.telegram.streaming.asyncio.sleep", new_callable=AsyncMock) as sleep_mock:
        await stream_agent_reply(
            bot,
            chat_id=1,
            agent=MagicMock(),
            deps=MagicMock(),
            user_prompt="hi",
        )

    assert edit_calls["n"] == 3
    assert sleep_mock.await_count == 2
    assert bot.send_message.await_count == 1
