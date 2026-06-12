"""Agent usage limits and graceful limit handling."""

from __future__ import annotations

from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.usage import UsageLimits

from bark.config import Settings


def usage_limits_for_settings(settings: Settings) -> UsageLimits:
    """Build pydantic-ai usage limits from config. None request_limit = unlimited."""
    return UsageLimits(request_limit=settings.agent_request_limit)


def usage_limit_reply(exc: UsageLimitExceeded, partial_text: str) -> str:
    """User-facing message when a turn hits a usage cap."""
    detail = str(exc).strip()
    if partial_text.strip():
        return (
            f"{partial_text.strip()}\n\n"
            "⚠️ I hit a usage limit and stopped early "
            f"({detail}). Say <b>continue</b> to pick up where I left off, "
            "or set <code>AGENT_REQUEST_LIMIT=</code> empty in .env for no cap."
        )
    return (
        "⚠️ This task needed more model calls than allowed and was stopped "
        f"({detail}). Try a narrower request, say <b>continue</b> after I make "
        "partial progress, or set <code>AGENT_REQUEST_LIMIT=</code> empty for no cap."
    )
