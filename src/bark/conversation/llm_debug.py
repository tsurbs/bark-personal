"""Per-turn LLM call debug metadata (OpenRouter / provider responses)."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
)

from bark.config import Settings


def should_track_llm_debug(settings: Settings) -> bool:
    """Whether to collect per-request provider metadata for this turn."""
    return settings.debug_timing


@dataclass
class TurnLlmDebugTracker:
    """Accumulates serialized provider metadata for each model exchange in a turn."""

    calls: list[dict[str, Any]] = field(default_factory=list)

    def to_api(self) -> dict[str, Any]:
        return {"calls": self.calls}

    def has_data(self) -> bool:
        return bool(self.calls)


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if dataclasses.is_dataclass(value):
        return {key: _jsonable(getattr(value, key)) for key in value.__dataclass_fields__}
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return str(value)


def serialize_model_part(part: Any) -> dict[str, Any]:
    """Serialize one request/response part for debug output."""
    payload = _jsonable(part)
    if isinstance(payload, dict):
        payload.setdefault("part_kind", getattr(part, "part_kind", None))
    return payload if isinstance(payload, dict) else {"value": payload}


def serialize_model_response(response: ModelResponse) -> dict[str, Any]:
    """Serialize provider metadata from one model response."""
    tool_calls = [
        {
            "tool_name": part.tool_name,
            "tool_call_id": part.tool_call_id,
            "args": _jsonable(part.args),
            "tool_kind": part.tool_kind,
            "provider_name": part.provider_name,
            "provider_details": _jsonable(part.provider_details),
        }
        for part in response.parts
        if isinstance(part, ToolCallPart)
    ]
    return {
        "kind": "response",
        "model_name": response.model_name,
        "provider_name": response.provider_name,
        "provider_url": response.provider_url,
        "provider_details": _jsonable(response.provider_details),
        "provider_response_id": response.provider_response_id,
        "finish_reason": response.finish_reason,
        "run_id": response.run_id,
        "conversation_id": response.conversation_id,
        "metadata": _jsonable(response.metadata),
        "state": _jsonable(response.state),
        "timestamp": _jsonable(response.timestamp),
        "usage": _jsonable(response.usage),
        "tool_calls": tool_calls,
        "parts": [serialize_model_part(part) for part in response.parts],
    }


def serialize_model_request(request: ModelRequest) -> dict[str, Any]:
    """Serialize tool returns and other request parts sent back to the model."""
    tool_returns = [
        {
            "tool_name": part.tool_name,
            "tool_call_id": part.tool_call_id,
            "content": _jsonable(part.content),
            "tool_kind": part.tool_kind,
            "metadata": _jsonable(part.metadata),
            "outcome": _jsonable(part.outcome),
            "timestamp": _jsonable(part.timestamp),
        }
        for part in request.parts
        if isinstance(part, ToolReturnPart)
    ]
    return {
        "kind": "request",
        "tool_returns": tool_returns,
        "parts": [serialize_model_part(part) for part in request.parts],
    }


def serialize_model_message(message: ModelMessage) -> dict[str, Any]:
    if isinstance(message, ModelResponse):
        return serialize_model_response(message)
    if isinstance(message, ModelRequest):
        return serialize_model_request(message)
    return {"kind": "unknown", "repr": repr(message)}


def record_llm_run_debug(tracker: TurnLlmDebugTracker, result) -> None:
    """Record per-request provider metadata from an agent run result."""
    for index, message in enumerate(result.new_messages(), start=1):
        if not isinstance(message, (ModelRequest, ModelResponse)):
            continue
        payload = serialize_model_message(message)
        payload["index"] = index
        tracker.calls.append(payload)


def format_llm_debug_json(tracker: TurnLlmDebugTracker) -> str:
    """Pretty JSON for CLI / logs."""
    return json.dumps(tracker.to_api(), indent=2, ensure_ascii=False)
