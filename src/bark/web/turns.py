"""Per-chat turn tracking for WebSocket agent runs."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field


@dataclass
class ActiveTurn:
    turn_id: str
    thread_id: str
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)


_active_turns: dict[str, ActiveTurn] = {}


def get_active_turn(chat_id: str) -> ActiveTurn | None:
    return _active_turns.get(chat_id)


def try_acquire_turn(chat_id: str, turn_id: str, thread_id: str) -> ActiveTurn | None:
    """Register a turn unless another turn is already in progress."""
    existing = _active_turns.get(chat_id)
    if existing is not None and existing.turn_id != turn_id:
        return None
    turn = ActiveTurn(turn_id=turn_id, thread_id=thread_id)
    _active_turns[chat_id] = turn
    return turn


def release_turn(chat_id: str, turn_id: str) -> None:
    existing = _active_turns.get(chat_id)
    if existing is not None and existing.turn_id == turn_id:
        _active_turns.pop(chat_id, None)


def cancel_turn(chat_id: str, turn_id: str) -> bool:
    existing = _active_turns.get(chat_id)
    if existing is None or existing.turn_id != turn_id:
        return False
    existing.cancel_event.set()
    return True
