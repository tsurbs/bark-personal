"""Tests for terminal scrollback formatting."""

from bark.coding.terminal import format_terminal_context, strip_ansi


def test_strip_ansi_removes_color_codes():
    raw = b"\x1b[31merror\x1b[0m ok"
    assert strip_ansi(raw) == "error ok"


def test_format_terminal_context_tails_lines():
    lines = "\n".join(f"line-{i}" for i in range(200))
    text = format_terminal_context(lines.encode(), tail_lines=5)
    assert "line-195" in text
    assert "line-0" not in text


def test_format_terminal_context_truncates_long_text():
    text = format_terminal_context(b"x" * 20_000, max_chars=100)
    assert text.startswith("…")
    assert len(text) <= 102
