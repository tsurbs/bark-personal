"""Wire agent turn callbacks to WebSocket events."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from bark.web.ws import ConnectionManager


def make_ws_callbacks(
    chat_id: str,
    ws_manager: ConnectionManager,
    *,
    turn_id: str,
    thread_id: str,
) -> tuple[
    Callable[[str], Awaitable[None]],
    Callable[[str], Awaitable[None]],
    Callable[[str], Awaitable[None]],
]:
    """Return on_status, on_text, and on_rotation_suggest callbacks."""

    async def on_status(text: str) -> None:
        await ws_manager.emit(
            chat_id,
            "status",
            text=text,
            turn_id=turn_id,
            thread_id=thread_id,
        )

    async def on_text(text: str) -> None:
        await ws_manager.emit(
            chat_id,
            "text.delta",
            text=text,
            turn_id=turn_id,
            thread_id=thread_id,
        )

    async def on_rotation_suggest(reason: str) -> None:
        await ws_manager.emit(
            chat_id,
            "thread.suggest",
            reason=reason,
            turn_id=turn_id,
            thread_id=thread_id,
        )

    return on_status, on_text, on_rotation_suggest
