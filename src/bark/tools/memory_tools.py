"""Long-term memory and conversation recall tools."""

from pydantic_ai import RunContext
from sqlalchemy import delete, select

from bark.agent.deps import AgentDeps
from bark.db.models import Memory
from bark.memory.fts import search_memories
from bark.memory.message_search import search_past_messages
from bark.memory.store import get_or_create_chat


async def remember(ctx: RunContext[AgentDeps], fact: str) -> str:
    """Store a fact in long-term memory for future conversations."""
    db = ctx.deps.db
    if db is None:
        return "Database is not available."
    memory = Memory(content=fact, source="agent")
    db.add(memory)
    await db.commit()
    return f"Remembered: {fact}"


async def recall(ctx: RunContext[AgentDeps], query: str) -> str:
    """Search long-term memory for relevant facts."""
    if ctx.deps.db is None:
        return "Database is not available."
    memories = await search_memories(ctx.deps.db, ctx.deps.settings, query)
    if not memories:
        return "No relevant memories found."
    lines = [f"- [{m.id[:8]}] {m.content}" for m in memories]
    return "Relevant memories:\n" + "\n".join(lines)


async def recall_conversation(ctx: RunContext[AgentDeps], query: str) -> str:
    """Search messages from earlier chat sessions when the user asks about past
    conversations, decisions, or details that are not in the current session context.
    Use for questions like "what did we decide last week?" or "what did I say about X
    before?" — not for long-term facts (use recall for those)."""
    if ctx.deps.db is None or ctx.deps.chat_id is None:
        return "Database is not available."
    chat = await get_or_create_chat(ctx.deps.db, ctx.deps.chat_id)
    messages = await search_past_messages(
        ctx.deps.db,
        ctx.deps.settings,
        ctx.deps.chat_id,
        chat.thread_id,
        query,
    )
    if not messages:
        return "No matching messages from earlier sessions."
    lines = [
        f"[{m.created_at.strftime('%Y-%m-%d %H:%M UTC')}, earlier session] {m.role}: {m.content}"
        for m in messages
    ]
    return "\n".join(lines)


async def forget(ctx: RunContext[AgentDeps], memory_id: str) -> str:
    """Delete a memory by its ID prefix or full ID."""
    if ctx.deps.db is None:
        return "Database is not available."
    result = await ctx.deps.db.execute(select(Memory))
    matches = [m for m in result.scalars().all() if m.id.startswith(memory_id) or m.id == memory_id]
    if not matches:
        return f"No memory found matching '{memory_id}'."
    for memory in matches:
        await ctx.deps.db.execute(delete(Memory).where(Memory.id == memory.id))
    await ctx.deps.db.commit()
    return f"Deleted {len(matches)} memory record(s)."
