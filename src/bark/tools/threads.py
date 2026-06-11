"""Conversation thread management tools."""

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.memory.store import get_or_create_chat
from bark.memory.thread_merge import find_past_thread_for_merge
from bark.memory.thread_merge import merge_threads as merge_thread_records


async def merge_threads(ctx: RunContext[AgentDeps], query: str) -> str:
    """Merge an earlier conversation thread into the current one.

    Use when the user wants to combine this session with a past discussion, e.g.
    "merge this with the thread about the Pi" or "combine with our earlier chat
    about vacation plans".
    """
    if ctx.deps.db is None or ctx.deps.chat_id is None:
        return "Database is not available."

    chat = await get_or_create_chat(ctx.deps.db, ctx.deps.chat_id)
    match = await find_past_thread_for_merge(
        ctx.deps.db,
        ctx.deps.settings,
        ctx.deps.chat_id,
        chat.thread_id,
        query,
    )
    if match is None:
        return f"No matching past thread found for: {query!r}."

    source_thread_id, summary_snippet = match
    result = await merge_thread_records(
        ctx.deps.db,
        ctx.deps.settings,
        chat,
        source_thread_id,
        chat.thread_id,
    )

    parts = [
        f"Merged {result.messages_merged} message(s) from past thread "
        f"{source_thread_id[:8]} into the current thread {result.target_thread_id[:8]}."
    ]
    if summary_snippet:
        parts.append(f"Matched: {summary_snippet}")
    if result.summaries_deleted:
        parts.append(f"Cleared {result.summaries_deleted} stale summary record(s).")
    if result.active_thread_updated:
        parts.append("Active thread now points at the merged thread.")
    return " ".join(parts)
