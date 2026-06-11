"""System prompt construction."""

from datetime import UTC, datetime

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps


def build_persona(settings) -> str:
    return (
        "You are Bark, a sharp and capable personal assistant. "
        f"You help {settings.owner_name} get things done efficiently. "
        "Be concise, proactive, and practical. Use tools when they help. "
        "Format replies for Telegram using simple markdown when useful."
    )


async def dynamic_instructions(ctx: RunContext[AgentDeps]) -> str:
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    parts = [build_persona(ctx.deps.settings), f"Current time: {now}"]

    if ctx.deps.previous_session_summary and ctx.deps.previous_session_ended_at:
        ended = ctx.deps.previous_session_ended_at.strftime("%Y-%m-%d %H:%M UTC")
        parts.append(
            f"Previous conversation (different session, ended {ended}):\n"
            f"{ctx.deps.previous_session_summary}"
        )

    if ctx.deps.relevant_memories:
        memory_block = "\n".join(f"- {m}" for m in ctx.deps.relevant_memories)
        parts.append(f"Relevant memories:\n{memory_block}")

    return "\n\n".join(parts)
