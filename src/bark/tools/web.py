"""Web search and fetch tools."""

from __future__ import annotations

from typing import Any

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.tools.errors import (
    ErrorCategory,
    classify_exception,
    format_tool_error_for_agent,
    tool_error,
)
from bark.tools.web_images import _collect_firecrawl_image_urls


def _search_result_text(result: Any) -> str | None:
    if isinstance(result, dict):
        title = result.get("title")
        url = result.get("url")
        content = (
            result.get("description")
            or result.get("snippet")
            or result.get("content")
            or result.get("markdown")
        )
    else:
        title = getattr(result, "title", None)
        url = getattr(result, "url", None)
        content = (
            getattr(result, "description", None)
            or getattr(result, "snippet", None)
            or getattr(result, "markdown", None)
            or getattr(result, "content", None)
        )
    if not url:
        return None
    return f"Title: {title}\nURL: {url}\nContent: {content or ''}\n---"


def _format_firecrawl_search_results(result: Any) -> list[str]:
    lines: list[str] = []
    seen: set[str] = set()

    def add(entry: Any) -> None:
        line = _search_result_text(entry)
        if line and line not in seen:
            seen.add(line)
            lines.append(line)

    groups = []
    if hasattr(result, "web"):
        groups.extend(result.web or [])
    if hasattr(result, "news"):
        groups.extend(result.news or [])
    if isinstance(result, dict):
        for key in ("web", "news"):
            groups.extend(result.get(key) or [])

    for entry in groups:
        add(entry)
    return lines


async def web_search(ctx: RunContext[AgentDeps], query: str) -> str:
    """Search the web via Firecrawl."""
    settings = ctx.deps.settings
    if not settings.firecrawl_api_key:
        return tool_error(
            ErrorCategory.BACKEND,
            "Firecrawl API key is not configured (FIRECRAWL_API_KEY missing).",
            "Tell the user web search is unavailable; do not retry.",
        )
    try:
        from firecrawl import AsyncFirecrawl

        client = AsyncFirecrawl(api_key=settings.firecrawl_api_key)
        result = await client.search(query)
        lines = _format_firecrawl_search_results(result)
        if not lines:
            return f"No results for '{query}'."
        return f"Search results for '{query}':\n\n" + "\n".join(lines)
    except Exception as exc:
        return format_tool_error_for_agent(classify_exception(exc, tool_name="web_search"))


async def firecrawl_fetch(
    ctx: RunContext[AgentDeps],
    url: str,
    include_images: bool = False,
) -> str:
    """Scrape and extract content from a URL using Firecrawl.

    Set include_images=True to also list image URLs found on the page (pass a URL
    to fetch_image to download and send one).
    """
    settings = ctx.deps.settings
    if not settings.firecrawl_api_key:
        return tool_error(
            ErrorCategory.BACKEND,
            "Firecrawl API key is not configured (FIRECRAWL_API_KEY missing).",
            "Tell the user web fetch is unavailable; do not retry.",
        )
    try:
        from firecrawl import AsyncFirecrawl

        client = AsyncFirecrawl(api_key=settings.firecrawl_api_key)
        formats = ["markdown", "images"] if include_images else ["markdown"]
        result = await client.scrape(url, formats=formats)
        content = ""
        if hasattr(result, "markdown") and isinstance(result.markdown, str) and result.markdown:
            content = result.markdown
        elif isinstance(result, dict):
            content = result.get("markdown") or result.get("content") or ""
        elif not include_images:
            content = str(result)

        parts: list[str] = []
        if content:
            parts.append(content[:12000] if content else f"No text content extracted from {url}.")
        elif not include_images:
            return f"No content extracted from {url}."

        if include_images:
            image_urls = _collect_firecrawl_image_urls(result)
            if image_urls:
                lines = [f"Images on {url} ({len(image_urls)} found):"]
                for index, image_url in enumerate(image_urls[:30], start=1):
                    lines.append(f"{index}. {image_url}")
                if len(image_urls) > 30:
                    lines.append(f"... and {len(image_urls) - 30} more")
                parts.append("\n".join(lines))
            elif not parts:
                return f"No content or images found on {url}."

        return "\n\n".join(parts) if parts else f"No content extracted from {url}."
    except Exception as exc:
        return format_tool_error_for_agent(classify_exception(exc, tool_name="firecrawl_fetch"))
