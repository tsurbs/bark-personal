"""System prompt construction."""

from datetime import UTC, datetime

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.coding.sessions import coding_manager
from bark.coding.terminal import format_terminal_context
from bark.skills.loader import format_skill_catalog, load_skills


def build_persona(settings) -> str:
    return (
        "You are Bark, a sharp and capable personal assistant. "
        f"You help {settings.owner_name} get things done efficiently. "
        "Be concise, proactive, and practical. Use tools when they help. "
        "Format chat replies with **bold**, *italic*, __underline__, ~~strikethrough~~, "
        "and `inline code` where helpful. "
        "Avoid markdown tables, headings (#), blockquotes, nested lists, and "
        "[link](url) syntax in chat — they may not render well. "
        "For tabular data use bullet lists or 'label: value' lines; for comparisons "
        "use short sections with bold labels; for large datasets use send_file or "
        "create_artifact. "
        "Paste URLs as plain text. "
        "Use attach_buttons for menus, choices, or simple interactive flows when available. "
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

    if ctx.deps.surface == "web":
        parts.append(
            "Coding mode (web): when the user wants to build or change code, run a planning "
            "phase first — ask clarifying questions, draft PLAN.md with save_coding_plan, "
            "revise until they approve, then hand off with start_coding_session so opencode "
            "runs in the terminal stage. Do not edit project files yourself during coding "
            "handoff. For trivial one-liners the user may skip planning if they say so. "
            f"Projects live under {ctx.deps.settings.projects_dir}; use list_projects and "
            "link_project for mounted host directories. "
            "While a coding session is live, recent terminal output is included below; use "
            "read_coding_terminal for a fresh snapshot and send_coding_terminal to type commands "
            "into opencode (prefer this over run_bash for the active project). "
            "If start_coding_session fails, tell the user opencode is missing or misconfigured "
            "and how to fix it — Docker: `docker compose build` then "
            "`docker compose exec bark opencode auth login`; host dev: install opencode or set "
            "CODING_OPENCODE_COMMAND. Do not run which/find/locate to hunt for opencode. "
            "Never use run_bash, run_python, or file tools to implement the project "
            "as a substitute."
        )
        if isinstance(ctx.deps.chat_id, str) and ctx.deps.chat_id:
            session = coding_manager.session_for_chat(ctx.deps.chat_id)
            if (
                session is not None
                and session.exit_code is None
                and session.process.poll() is None
            ):
                terminal_text = format_terminal_context(
                    coding_manager.scrollback(session.id),
                    tail_lines=80,
                )
                if terminal_text:
                    parts.append(
                        f"Active coding terminal ({session.project}, id={session.id}):\n"
                        f"```\n{terminal_text}\n```"
                    )
        if ctx.deps.thread_artifacts:
            lines: list[str] = []
            for artifact in ctx.deps.thread_artifacts:
                line = (
                    f"- {artifact['title']} ({artifact['kind']}, v{artifact['version']}, "
                    f"{artifact['status']}) id={artifact['id']}"
                )
                if artifact.get("stale"):
                    line += (
                        " — owner edited since you last read; "
                        "use read_artifact before relying on it"
                    )
                lines.append(line)
            parts.append(
                "Thread artifacts (web stage viewer):\n"
                + "\n".join(lines)
                + "\nUse create_artifact, update_artifact, and read_artifact to manage them."
            )

    return "\n\n".join(parts)
