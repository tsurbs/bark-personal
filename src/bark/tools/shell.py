"""Shell execution in the workspace directory."""

import asyncio
from pathlib import Path

from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.tools.errors import (
    ErrorCategory,
    classify_exception,
    format_tool_error_for_agent,
    tool_error,
)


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
        return tool_error(
            ErrorCategory.RETRYABLE,
            "Command timed out after 60 seconds.",
            "Retry with a simpler command or longer-running approach.",
        )
    except Exception as exc:
        return format_tool_error_for_agent(classify_exception(exc, tool_name="run_bash"))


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
        return tool_error(
            ErrorCategory.RETRYABLE,
            "Script timed out after 120 seconds.",
            "Retry with a simpler script or split the work.",
        )
    except Exception as exc:
        return format_tool_error_for_agent(classify_exception(exc, tool_name="run_python"))
    finally:
        script_path.unlink(missing_ok=True)
