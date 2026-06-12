"""System prompt construction."""

from datetime import UTC, datetime

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.skills.loader import format_skill_catalog, load_skills


def build_persona(settings) -> str:
    return (
        "You are Bark, a sharp and capable personal assistant. "
        f"You help {settings.owner_name} get things done efficiently. "
        "Be concise, proactive, and practical. Use tools when they help. "
        "Format replies for Telegram using only supported styles: "
        "**bold**, *italic*, __underline__, ~~strikethrough~~, and `inline code`. "
        "Telegram does not render markdown tables, headings (#), blockquotes, "
        "nested lists, or [link](url) syntax — they show up as raw characters. "
        "For tabular data use bullet lists or 'label: value' lines; for comparisons "
        "use short sections with bold labels; for large datasets use send_file. "
        "Paste URLs as plain text (Telegram auto-links them). "
        "Use attach_buttons for menus, choices, or simple interactive flows in Telegram. "
        f"Files you create or receive persist under {settings.files_dir}; "
        "use list_files to find earlier files and send_file to deliver them again."
    )


async def dynamic_instructions(ctx: RunContext[AgentDeps]) -> str:
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    parts = [build_persona(ctx.deps.settings), f"Current time: {now}"]

    if ctx.deps.previous_session_summary and ctx.deps.previous_session_ended_at:
        ended = ctx.deps.previous_session_ended_at.strftime("%Y-%m-%d %H:%M UTC")
        parts.append(
            f"Related past conversation (ended {ended}):\n"
            f"{ctx.deps.previous_session_summary}"
        )

    if ctx.deps.relevant_memories:
        memory_block = "\n".join(f"- {m}" for m in ctx.deps.relevant_memories)
        parts.append(f"Relevant memories:\n{memory_block}")

    skill_catalog = format_skill_catalog(load_skills(ctx.deps.settings.workspace_dir))
    if skill_catalog:
        parts.append(skill_catalog)

    return "\n\n".join(parts)
