"""Shell execution in the workspace directory."""

import asyncio
from pathlib import Path

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps


async def run_bash(ctx: RunContext[AgentDeps], command: str) -> str:
    """Execute a bash command in the workspace directory."""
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
    """Execute a Python script in the workspace directory.

    The project venv is on PATH, so installed packages (e.g. fpdf2) are available.
    """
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
