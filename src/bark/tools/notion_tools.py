"""Notion integration tools."""

from notion_client import AsyncClient
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps


def _client(settings) -> AsyncClient | None:
    if not settings.notion_api_key:
        return None
    return AsyncClient(auth=settings.notion_api_key)


async def search_notion(ctx: RunContext[AgentDeps], query: str) -> str:
    """Search Notion pages in the workspace."""
    notion = _client(ctx.deps.settings)
    if notion is None:
        return "Notion API key is not configured."
    try:
        results = await notion.search(
            query=query,
            sort={"direction": "descending", "timestamp": "last_edited_time"},
        )
        lines = []
        for item in results.get("results", []):
            title = "Untitled"
            for prop_data in item.get("properties", {}).values():
                if prop_data.get("type") == "title":
                    title_arr = prop_data.get("title", [])
                    if title_arr:
                        title = title_arr[0].get("plain_text", "Untitled")
                    break
            lines.append(f"- {title} | ID: {item['id']} | {item.get('url', '')}")
        if not lines:
            return f"No Notion results for '{query}'."
        return "Notion results:\n" + "\n".join(lines)
    except Exception as exc:
        return f"Notion search failed: {exc}"


async def read_notion_page(ctx: RunContext[AgentDeps], page_id: str) -> str:
    """Read text content from a Notion page."""
    notion = _client(ctx.deps.settings)
    if notion is None:
        return "Notion API key is not configured."
    try:
        blocks = []
        cursor = None
        while True:
            response = await notion.blocks.children.list(block_id=page_id, start_cursor=cursor)
            blocks.extend(response.get("results", []))
            cursor = response.get("next_cursor")
            if not cursor:
                break
        parts: list[str] = []
        for block in blocks:
            block_type = block.get("type", "")
            if block_type and block_type in block:
                for rt in block[block_type].get("rich_text", []):
                    parts.append(rt.get("plain_text", ""))
                parts.append("\n")
        content = "".join(parts).strip()
        return content or f"No text content on page {page_id}."
    except Exception as exc:
        return f"Failed to read Notion page: {exc}"
