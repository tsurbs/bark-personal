"""Format PTY scrollback for agent context."""

from __future__ import annotations

import re

# Minimal ANSI/CSI strip — good enough for LLM context.
_ANSI_RE = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]"  # CSI sequences
    r"|\x1b\][^\x07]*(?:\x07|\x1b\\)"  # OSC
    r"|\x1b[PX^_][^\x1b]*\x1b\\"  # DCS/SOS/PM/APC
    r"|\x1b[@-Z\\-_]"  # single-char escapes
    r"|\x07"  # bell
)


def strip_ansi(data: bytes | str) -> str:
    if isinstance(data, bytes):
        text = data.decode("utf-8", errors="replace")
    else:
        text = data
    return _ANSI_RE.sub("", text)


def format_terminal_context(
    scrollback: bytes,
    *,
    max_chars: int = 8000,
    tail_lines: int | None = None,
) -> str:
    """Return a readable tail of terminal output for the agent."""
    text = strip_ansi(scrollback)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if tail_lines is not None and len(lines) > tail_lines:
        lines = lines[-tail_lines:]
        text = "\n".join(lines)
    if len(text) > max_chars:
        text = "…\n" + text[-max_chars:]
    return text.strip()
