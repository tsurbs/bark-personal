"""Web search and fetch tools."""

from pydantic_ai import RunContext
from tavily import AsyncTavilyClient

from bark.agent.deps import AgentDeps


async def web_search(ctx: RunContext[AgentDeps], query: str) -> str:
    """Search the web using Tavily.

    Use for quick fact-finding and source discovery. For industry trends reports and
    other multi-angle research, prefer delegate_research for parallel deep dives, then
    use web_search to fill gaps or verify specific claims. Pair with firecrawl_fetch
    when you need full page text from a result URL.
    """
    settings = ctx.deps.settings
    if not settings.tavily_api_key:
        return "Tavily API key is not configured."
    try:
        client = AsyncTavilyClient(api_key=settings.tavily_api_key)
        response = await client.search(query=query, search_depth="advanced")
        lines = []
        for result in response.get("results", []):
            lines.append(
                f"Title: {result.get('title')}\n"
                f"URL: {result.get('url')}\n"
                f"Content: {result.get('content')}\n---"
            )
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
