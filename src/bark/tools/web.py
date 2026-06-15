"""Web search and fetch tools."""

from __future__ import annotations

from typing import Any

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps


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
    """Search the web using Firecrawl.

    Use for quick fact-finding and source discovery. For industry trends reports and
    other multi-angle research, prefer delegate_research for parallel deep dives, then
    use web_search to fill gaps or verify specific claims. Pair with firecrawl_fetch
    when you need full page text from a result URL.
    """
    settings = ctx.deps.settings
    if not settings.firecrawl_api_key:
        return "Firecrawl API key is not configured."
    try:
        from firecrawl import AsyncFirecrawl

        client = AsyncFirecrawl(api_key=settings.firecrawl_api_key)
        result = await client.search(query)
        lines = _format_firecrawl_search_results(result)
        if not lines:
            return f"No results for '{query}'."
        return f"Search results for '{query}':\n\n" + "\n".join(lines)
    except Exception as exc:
        return f"Search failed: {exc}"


async def firecrawl_fetch(ctx: RunContext[AgentDeps], url: str) -> str:
    """Scrape and extract text content from a URL using Firecrawl.

    For images on the page, use firecrawl_page_images instead.
    """
    settings = ctx.deps.settings
    if not settings.firecrawl_api_key:
        return "Firecrawl API key is not configured."
    try:
        from firecrawl import AsyncFirecrawl

        client = AsyncFirecrawl(api_key=settings.firecrawl_api_key)
        result = await client.scrape(url, formats=["markdown"])
        content = ""
        if hasattr(result, "markdown") and result.markdown:
            content = result.markdown
        elif isinstance(result, dict):
            content = result.get("markdown") or result.get("content") or str(result)
        else:
            content = str(result)
        return content[:12000] if content else f"No content extracted from {url}."
    except Exception as exc:
        return f"Fetch failed: {exc}"
