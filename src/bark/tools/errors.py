"""Structured tool errors for agent-facing recovery hints."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic_ai.capabilities.abstract import AbstractCapability

if TYPE_CHECKING:
    from pydantic_ai._run_context import AgentDepsT, RunContext
    from pydantic_ai.messages import ToolCallPart
    from pydantic_ai.tools import ToolDefinition

_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|token|secret|password|authorization)\s*[=:]\s*\S+"),
    re.compile(r"(?i)bearer\s+[a-z0-9\-_.]+", re.IGNORECASE),
    re.compile(r"sk-[a-zA-Z0-9]{20,}"),
)


class ErrorCategory(StrEnum):
    RETRYABLE = "retryable"
    USER_FIXABLE = "user_fixable"
    BACKEND = "backend"
    PERMANENT = "permanent"


@dataclass(frozen=True, slots=True)
class ToolError(Exception):
    """Structured tool failure the agent can act on."""

    category: ErrorCategory
    message: str
    hint: str | None = None

    def __str__(self) -> str:
        return format_tool_error_for_agent(self)


def format_tool_error_for_agent(err: ToolError) -> str:
    text = f"ERROR [{err.category}]: {err.message}"
    if err.hint:
        text = f"{text} {err.hint}"
    return text


def tool_error(category: ErrorCategory, message: str, hint: str | None = None) -> str:
    """Return a formatted error string for str-returning tools."""
    return format_tool_error_for_agent(ToolError(category, message, hint))


def safe_error_message(exc: Exception, *, max_len: int = 500) -> str:
    """Return a safe, truncated exception message (no secrets)."""
    msg = str(exc).strip() or type(exc).__name__
    for pattern in _SECRET_PATTERNS:
        msg = pattern.sub("<redacted>", msg)
    if len(msg) > max_len:
        return f"{msg[: max_len - 3]}..."
    return msg


def _is_auth_error(msg: str) -> bool:
    lowered = msg.lower()
    return any(
        token in lowered
        for token in (
            "invalid_grant",
            "invalid credentials",
            "unauthorized",
            "authentication",
            "access denied",
            "401",
            "403",
        )
    )


def _is_rate_limit(msg: str) -> bool:
    lowered = msg.lower()
    return "rate limit" in lowered or "429" in lowered or "quota" in lowered


def classify_exception(exc: Exception, *, tool_name: str = "") -> ToolError:
    """Map an unexpected exception to a structured ToolError."""
    if isinstance(exc, ToolError):
        return exc

    msg = safe_error_message(exc)
    prefix = f"{tool_name}: " if tool_name else ""

    if isinstance(exc, FileNotFoundError):
        return ToolError(ErrorCategory.USER_FIXABLE, f"{prefix}{msg}".strip())

    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return ToolError(
            ErrorCategory.RETRYABLE,
            f"{prefix}Operation timed out.".strip(),
            "Try again in a moment.",
        )

    if isinstance(exc, PermissionError):
        return ToolError(
            ErrorCategory.PERMANENT,
            f"{prefix}{msg}".strip(),
            "Do not retry; explain the permission issue to the user.",
        )

    if isinstance(exc, ValueError):
        return ToolError(
            ErrorCategory.USER_FIXABLE,
            f"{prefix}{msg}".strip(),
            "Fix the arguments and retry.",
        )

    try:
        import httpx

        if isinstance(exc, httpx.TimeoutException):
            return ToolError(
                ErrorCategory.RETRYABLE,
                f"{prefix}Network timeout.".strip(),
                "Try again or use an alternate source.",
            )
        if isinstance(exc, httpx.HTTPStatusError):
            status = exc.response.status_code
            if status in {408, 429, 500, 502, 503, 504}:
                category = ErrorCategory.RETRYABLE
                hint = "Transient HTTP error; try again shortly."
            elif status in {401, 403}:
                category = ErrorCategory.BACKEND
                hint = "Auth or permission issue; tell the user, do not retry blindly."
            else:
                category = ErrorCategory.BACKEND
                hint = "HTTP request failed; explain to the user."
            return ToolError(category, f"{prefix}HTTP {status}: {msg}".strip(), hint)
        if isinstance(exc, httpx.HTTPError):
            return ToolError(
                ErrorCategory.RETRYABLE,
                f"{prefix}Network error: {msg}".strip(),
                "Try again or use an alternate source.",
            )
    except ImportError:
        pass

    if isinstance(exc, ConnectionError | OSError):
        return ToolError(
            ErrorCategory.RETRYABLE,
            f"{prefix}Connection failed: {msg}".strip(),
            "Try again or use an alternate source.",
        )

    if _is_auth_error(msg):
        return ToolError(
            ErrorCategory.BACKEND,
            f"{prefix}{msg}".strip(),
            "Auth or configuration issue; tell the user to fix integration setup.",
        )

    if _is_rate_limit(msg):
        return ToolError(
            ErrorCategory.RETRYABLE,
            f"{prefix}{msg}".strip(),
            "Rate limited; wait and retry once.",
        )

    return ToolError(
        ErrorCategory.BACKEND,
        f"{prefix}{msg}".strip() if prefix else msg,
        "Unexpected failure; explain to the user instead of retrying blindly.",
    )


class ToolErrorCapability(AbstractCapability[Any]):
    """Convert unhandled tool exceptions into structured agent-facing errors."""

    async def on_tool_execute_error(
        self,
        ctx: RunContext[AgentDepsT],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: dict[str, Any],
        error: Exception,
    ) -> str:
        err = error if isinstance(error, ToolError) else classify_exception(
            error, tool_name=call.tool_name
        )
        return format_tool_error_for_agent(err)
