"""Tests for Telegram message formatting and HTML-aware splitting."""

import re

import pytest

from bark.telegram.formatting import (
    THREAD_BADGES,
    markdown_to_telegram_html,
    split_message,
    thread_badge,
)

_TAG_RE = re.compile(
    r"<(/?)(code|b|i|u|s)(?:\s[^>]*)?>",
    re.IGNORECASE,
)
_ENTITY_RE = re.compile(r"&(#[0-9]+|#x[0-9a-fA-F]+|[a-zA-Z]+);")


def _assert_balanced_html(text: str) -> None:
    stack: list[str] = []
    pos = 0
    while pos < len(text):
        tag_match = _TAG_RE.match(text, pos)
        if tag_match is not None:
            closing, name = tag_match.group(1), tag_match.group(2).lower()
            if closing:
                assert stack and stack[-1] == name
                stack.pop()
            else:
                stack.append(name)
            pos = tag_match.end()
        elif text[pos] == "&":
            entity_match = _ENTITY_RE.match(text, pos)
            assert entity_match is not None, f"broken entity at {pos}: {text[pos : pos + 8]!r}"
            pos = entity_match.end()
        elif text[pos] == "<":
            pytest.fail(f"broken tag at {pos}: {text[pos : pos + 8]!r}")
        else:
            pos += 1
    assert stack == []


def _assert_valid_chunks(chunks: list[str], limit: int) -> None:
    assert chunks
    for chunk in chunks:
        assert len(chunk) <= limit
        _assert_balanced_html(chunk)


def test_markdown_bold():
    assert "<b>hi</b>" in markdown_to_telegram_html("**hi**")


def test_split_long_message():
    text = "a" * 5000
    chunks = split_message(text, limit=4096)
    assert len(chunks) >= 2
    _assert_valid_chunks(chunks, 4096)


def test_thread_badge_deterministic():
    thread_id = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
    assert thread_badge(thread_id) == thread_badge(thread_id)
    assert thread_badge(thread_id) in THREAD_BADGES


def test_thread_badge_distinct_for_different_threads():
    badges = {thread_badge(f"thread-{i}") for i in range(32)}
    assert len(badges) > 1


def test_split_no_split_passthrough():
    text = "hello world"
    assert split_message(text, limit=4096) == [text]


def test_split_paragraph_boundaries():
    text = "paragraph one\n\nparagraph two\n\nparagraph three"
    chunks = split_message(text, limit=30)
    _assert_valid_chunks(chunks, 30)
    assert len(chunks) >= 2
    joined = "".join(chunks)
    assert "paragraph one" in joined
    assert "paragraph three" in joined


def test_split_long_paragraph_hard_split():
    text = "word " * 900  # ~4500 chars, single paragraph
    chunks = split_message(text.strip(), limit=100)
    assert len(chunks) >= 2
    _assert_valid_chunks(chunks, 100)
    assert "".join(chunks).replace("</b>", "").replace("<b>", "") == text.strip()


def test_split_does_not_break_inside_tag():
    # Force a split point that would fall inside "<code>" with a naive slice.
    inner = "x" * 90
    text = f"before <code>{inner}</code> after"
    chunks = split_message(text, limit=100)
    _assert_valid_chunks(chunks, 100)
    for chunk in chunks:
        assert "<co" not in chunk or "<code>" in chunk
        assert "de>" not in chunk or "</code>" in chunk


def test_split_does_not_break_inside_entity():
    text = ("plain " * 20) + "&amp;" + (" more" * 20)
    chunks = split_message(text, limit=50)
    _assert_valid_chunks(chunks, 50)
    for chunk in chunks:
        assert "&am" not in chunk or "&amp;" in chunk
        assert "mp;" not in chunk or "&amp;" in chunk


def test_split_closes_and_reopens_spanning_tag():
    limit = 80
    inner = "Z" * 120
    text = f"<b>{inner}</b>"
    chunks = split_message(text, limit=limit)
    assert len(chunks) >= 2
    _assert_valid_chunks(chunks, limit)
    assert chunks[0].endswith("</b>")
    assert chunks[1].startswith("<b>")
    assert "Z" in chunks[0]
    assert "Z" in chunks[1]


def test_split_every_chunk_within_limit():
    text = "<i>" + ("nested " * 200) + "</i>" + (" tail " * 200)
    limit = 120
    chunks = split_message(text, limit=limit)
    _assert_valid_chunks(chunks, limit)


def test_split_nested_tags():
    text = "<b>bold <i>and italic</i> still bold</b>" + ("!" * 200)
    limit = 60
    chunks = split_message(text, limit=limit)
    assert len(chunks) >= 2
    _assert_valid_chunks(chunks, limit)


def test_split_nested_tags_reopen_order():
    limit = 70
    padding = "x" * 100
    text = f"<b>bold <code>{padding}</code></b>"
    chunks = split_message(text, limit=limit)
    assert len(chunks) >= 2
    _assert_valid_chunks(chunks, limit)
    # Intermediate chunks must end with closing tags when split mid-nesting.
    for chunk in chunks[:-1]:
        assert chunk.endswith(("</code>", "</b>"))


def test_split_plain_text_unchanged_behavior():
    short = "alpha\n\nbeta"
    assert split_message(short, limit=4096) == [short]


def test_split_code_tag_with_entities():
    text = "<code>" + ("&amp;" * 40) + "</code>" + (" y" * 80)
    chunks = split_message(text, limit=60)
    _assert_valid_chunks(chunks, 60)
    for chunk in chunks:
        assert "<code>" not in chunk or "</code>" in chunk
