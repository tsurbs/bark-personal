"""WebSocket connection manager and JSON event protocol."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import WebSocket
from starlette.websockets import WebSocketState

logger = logging.getLogger(__name__)


def serialize_event(event_type: str, **payload: Any) -> str:
    """Build a server → client WebSocket JSON frame."""
    return json.dumps({"type": event_type, **payload})


class ConnectionManager:
    """Track active WebSocket connections per chat."""

    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = {}

    def is_connected(self, chat_id: str) -> bool:
        return bool(self._connections.get(chat_id))

    async def connect(self, chat_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.setdefault(chat_id, set()).add(websocket)

    def disconnect(self, chat_id: str, websocket: WebSocket) -> None:
        conns = self._connections.get(chat_id)
        if not conns:
            return
        conns.discard(websocket)
        if not conns:
            self._connections.pop(chat_id, None)

    async def emit(self, chat_id: str, event_type: str, **payload: Any) -> None:
        message = serialize_event(event_type, **payload)
        for ws in list(self._connections.get(chat_id, ())):
            if ws.application_state != WebSocketState.CONNECTED:
                self.disconnect(chat_id, ws)
                continue
            try:
                await ws.send_text(message)
            except Exception:
                logger.debug("WebSocket send failed; dropping connection", exc_info=True)
                self.disconnect(chat_id, ws)

    async def broadcast_reminder(self, chat_id: str, text: str) -> None:
        await self.emit(chat_id, "reminder", text=text)


# Module-level singleton used by routes, push, and scheduler notify
manager = ConnectionManager()
