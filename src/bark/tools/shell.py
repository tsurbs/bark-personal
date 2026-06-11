"""Sandboxed shell execution — always requires approval."""

import asyncio
from pathlib import Path

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps


async def _require_approval(ctx: RunContext[AgentDeps], description: str) -> bool:
    manager = ctx.deps.approval_manager
    chat_id = ctx.deps.chat_id
    if manager is None or chat_id is None:
        return False
    return await manager.request_approval(chat_id, description)


async def run_bash(ctx: RunContext[AgentDeps], command: str) -> str:
    """Execute a bash command in the workspace directory. Requires approval."""
    approved = await _require_approval(
        ctx,
        f"Run bash command:\n<code>{command}</code>",
    )
    if not approved:
        return "Command denied or approval timed out."

    workspace = Path(ctx.deps.settings.workspace_dir)
    workspace.mkdir(parents=True, exist_ok=True)

    try:
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=workspace,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60)
        output = stdout.decode()
        if stderr:
            output += f"\n--- STDERR ---\n{stderr.decode()}"
        return output or "Command completed with no output."
    except TimeoutError:
        return "Command timed out after 60 seconds."
    except Exception as exc:
        return f"Command failed: {exc}"


async def run_python(ctx: RunContext[AgentDeps], script: str) -> str:
    """Execute a Python script in the workspace directory. Requires approval."""
    approved = await _require_approval(
        ctx,
        f"Run Python script ({len(script)} chars):\n<pre>{script[:500]}</pre>",
    )
    if not approved:
        return "Script denied or approval timed out."

    workspace = Path(ctx.deps.settings.workspace_dir)
    workspace.mkdir(parents=True, exist_ok=True)
    script_path = workspace / "_tmp_script.py"
    script_path.write_text(script)

    try:
        proc = await asyncio.create_subprocess_exec(
            "python",
            str(script_path),
            cwd=workspace,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
        output = stdout.decode()
        if stderr:
            output += f"\n--- STDERR ---\n{stderr.decode()}"
        return output or "Script completed with no output."
    except TimeoutError:
        return "Script timed out after 120 seconds."
    except Exception as exc:
        return f"Script failed: {exc}"
    finally:
        script_path.unlink(missing_ok=True)
