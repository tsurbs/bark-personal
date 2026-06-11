from unittest.mock import MagicMock

import pytest

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.telegram.keyboards import (
    build_inline_keyboard,
    decode_ui_callback_data,
    encode_ui_callback_data,
    validate_button_data,
)
from bark.tools.types import InlineButton, InlineKeyboardLayout
from bark.tools.ui import attach_buttons


def test_encode_and_decode_ui_callback_data():
    encoded = encode_ui_callback_data("yes")
    assert encoded == "ui:yes"
    assert decode_ui_callback_data(encoded) == "yes"


def test_validate_button_data_rejects_empty_and_long_payload():
    with pytest.raises(ValueError, match="cannot be empty"):
        validate_button_data("  ")

    with pytest.raises(ValueError, match="at most"):
        validate_button_data("x" * 62)


def test_build_inline_keyboard_adds_ui_prefix():
    layout = InlineKeyboardLayout(
        rows=[[InlineButton(text="Yes", data="yes"), InlineButton(text="No", data="no")]]
    )
    markup = build_inline_keyboard(layout)
    assert markup.inline_keyboard[0][0].callback_data == "ui:yes"
    assert markup.inline_keyboard[0][1].callback_data == "ui:no"


@pytest.mark.asyncio
async def test_attach_buttons_sets_pending_keyboard():
    settings = Settings(
        TELEGRAM_BOT_TOKEN="t",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="k",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
    )
    deps = AgentDeps(db=None, settings=settings)
    ctx = MagicMock()
    ctx.deps = deps

    result = await attach_buttons(
        ctx,
        rows=[[InlineButton(text="A", data="a"), InlineButton(text="B", data="b")]],
    )

    assert deps.pending_keyboard is not None
    assert deps.pending_keyboard.rows[0][0].data == "a"
    assert "Attached 2 button(s)" in result
