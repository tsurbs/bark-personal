"""Inline keyboard helpers for agent-composed Telegram UI."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bark.tools.types import InlineKeyboardLayout

UI_CALLBACK_PREFIX = "ui:"
MAX_CALLBACK_DATA_BYTES = 64
MAX_UI_PAYLOAD_BYTES = MAX_CALLBACK_DATA_BYTES - len(UI_CALLBACK_PREFIX.encode())


def validate_button_data(data: str) -> None:
    payload = data.strip()
    if not payload:
        raise ValueError("Button data cannot be empty.")
    payload_len = len(payload.encode("utf-8"))
    if payload_len > MAX_UI_PAYLOAD_BYTES:
        raise ValueError(
            f"Button data must be at most {MAX_UI_PAYLOAD_BYTES} bytes; got {payload_len}."
        )


def encode_ui_callback_data(data: str) -> str:
    validate_button_data(data)
    return f"{UI_CALLBACK_PREFIX}{data.strip()}"


def decode_ui_callback_data(callback_data: str) -> str:
    if not callback_data.startswith(UI_CALLBACK_PREFIX):
        raise ValueError("Not a UI callback.")
    return callback_data[len(UI_CALLBACK_PREFIX) :]


def build_inline_keyboard(layout: InlineKeyboardLayout) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for row in layout.rows:
        if not row:
            continue
        buttons = []
        for button in row:
            callback_data = encode_ui_callback_data(button.data)
            buttons.append(InlineKeyboardButton(text=button.text, callback_data=callback_data))
        rows.append(buttons)
    if not rows:
        raise ValueError("Keyboard must include at least one button.")
    return InlineKeyboardMarkup(inline_keyboard=rows)


def button_label_for_callback(message_markup, callback_data: str) -> str | None:
    if message_markup is None:
        return None
    for row in message_markup.inline_keyboard:
        for button in row:
            if button.callback_data == callback_data:
                return button.text
    return None
