"""Telegram message formatting and splitting."""

import hashlib
import html
import re

THREAD_BADGES: tuple[str, ...] = ("🔵", "🟢", "🟣", "🟠", "🔴", "🟡", "🟤", "⚪")

_SUPPORTED_TAGS = frozenset({"code", "b", "i", "u", "s"})
_TAG_RE = re.compile(
    r"<(/?)(code|b|i|u|s)(?:\s[^>]*)?>",
    re.IGNORECASE,
)
_ENTITY_RE = re.compile(r"&(#[0-9]+|#x[0-9a-fA-F]+|[a-zA-Z]+);")


def thread_badge(thread_id: str) -> str:
    """Deterministic per-thread emoji badge (stable for the life of a thread)."""
    digest = hashlib.sha256(thread_id.encode()).digest()
    return THREAD_BADGES[digest[0] % len(THREAD_BADGES)]


def markdown_to_telegram_html(text: str) -> str:
    """Best-effort markdown → Telegram HTML."""
    if not text:
        return ""

    escaped = html.escape(text)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"\*([^*]+)\*", r"<i>\1</i>", escaped)
    escaped = re.sub(r"__([^_]+)__", r"<u>\1</u>", escaped)
    escaped = re.sub(r"~~([^~]+)~~", r"<s>\1</s>", escaped)
    return escaped


def _close_tags(stack: list[str]) -> str:
    return "".join(f"</{tag}>" for tag in reversed(stack))


def _reopen_tags(stack: list[str]) -> str:
    return "".join(f"<{tag}>" for tag in stack)


def _apply_tag(stack: list[str], closing: bool, tag: str) -> None:
    name = tag.lower()
    if name not in _SUPPORTED_TAGS:
        return
    if closing:
        if stack and stack[-1] == name:
            stack.pop()
    else:
        stack.append(name)


def _stack_after_text(initial: list[str], text: str) -> list[str]:
    stack = list(initial)
    pos = 0
    while pos < len(text):
        tag_match = _TAG_RE.match(text, pos)
        if tag_match is not None:
            _apply_tag(stack, bool(tag_match.group(1)), tag_match.group(2))
            pos = tag_match.end()
        else:
            pos += 1
    return stack


def _rendered_len(prefix_stack: list[str], body: str) -> int:
    end_stack = _stack_after_text(prefix_stack, body)
    return len(_reopen_tags(prefix_stack)) + len(body) + len(_close_tags(end_stack))


def _render_chunk(prefix_stack: list[str], body: str) -> str:
    end_stack = _stack_after_text(prefix_stack, body)
    return _reopen_tags(prefix_stack) + body + _close_tags(end_stack)


def _split_html_aware(
    text: str,
    limit: int,
    *,
    carry_stack: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Split *text* into independently valid HTML chunks, each <= *limit*."""
    if not text:
        return [], list(carry_stack or [])

    prefix_stack = list(carry_stack or [])
    reopen = _reopen_tags(prefix_stack)
    end_stack = _stack_after_text(prefix_stack, text)
    if len(reopen) + len(text) + len(_close_tags(end_stack)) <= limit:
        return [_render_chunk(prefix_stack, text)], end_stack

    chunks: list[str] = []
    start = 0
    length = len(text)
    stack = list(prefix_stack)

    while start < length:
        best_end = start
        best_stack = list(stack)
        scan = start
        scan_stack = list(stack)

        while scan < length:
            tag_match = _TAG_RE.match(text, scan)
            if tag_match is not None:
                _apply_tag(scan_stack, bool(tag_match.group(1)), tag_match.group(2))
                scan = tag_match.end()
            elif text[scan] == "&":
                entity_match = _ENTITY_RE.match(text, scan)
                scan = entity_match.end() if entity_match is not None else scan + 1
            else:
                scan += 1

            total = len(reopen) + (scan - start) + len(_close_tags(scan_stack))
            if total <= limit:
                best_end = scan
                best_stack = list(scan_stack)
            elif scan > start:
                break

        if best_end == start:
            scan = start
            scan_stack = list(stack)
            tag_match = _TAG_RE.match(text, scan)
            if tag_match is not None:
                _apply_tag(scan_stack, bool(tag_match.group(1)), tag_match.group(2))
                scan = tag_match.end()
            elif text[scan] == "&":
                entity_match = _ENTITY_RE.match(text, scan)
                scan = entity_match.end() if entity_match is not None else scan + 1
            else:
                scan += 1
            best_end = scan
            best_stack = list(scan_stack)

        chunks.append(reopen + text[start:best_end] + _close_tags(best_stack))
        stack = best_stack
        reopen = _reopen_tags(stack)
        start = best_end

    return chunks, stack


def split_message(text: str, limit: int = 4096) -> list[str]:
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    buffer = ""
    prefix_stack: list[str] = []

    for paragraph in text.split("\n\n"):
        sep = "\n\n" if buffer else ""
        candidate = buffer + sep + paragraph

        if _rendered_len(prefix_stack, candidate) <= limit:
            buffer = candidate
            continue

        if buffer:
            split_chunks, prefix_stack = _split_html_aware(
                buffer, limit, carry_stack=prefix_stack
            )
            chunks.extend(split_chunks)
            buffer = ""

        if _rendered_len(prefix_stack, paragraph) <= limit:
            buffer = paragraph
            continue

        split_chunks, prefix_stack = _split_html_aware(
            paragraph, limit, carry_stack=prefix_stack
        )
        chunks.extend(split_chunks)

    if buffer:
        rendered = _render_chunk(prefix_stack, buffer)
        if len(rendered) <= limit:
            chunks.append(rendered)
        else:
            split_chunks, _ = _split_html_aware(buffer, limit, carry_stack=prefix_stack)
            chunks.extend(split_chunks)

    return chunks or [text[:limit]]
