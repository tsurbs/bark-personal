"""Restart ended terminal artifacts with a fresh opencode session."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from bark.artifacts.store import reactivate_terminal_artifact
from bark.coding.sessions import coding_manager
from bark.config import Settings, get_settings
from bark.db.models import Artifact
from bark.tools.coding import project_from_terminal_artifact, spawn_coding_session
from bark.tools.errors import ToolError


class RestartTerminalError(Exception):
    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def restart_terminal_artifact(
    chat_id: str,
    artifact: Artifact,
    *,
    prompt: str = "",
    settings: Settings | None = None,
    db: AsyncSession | None = None,
) -> Artifact:
    """Spawn opencode and reactivate an existing terminal artifact row."""
    settings = settings or get_settings()
    if artifact.chat_id != chat_id:
        raise RestartTerminalError("Terminal artifact not found.", status_code=404)
    if artifact.kind != "terminal":
        raise RestartTerminalError("Not a terminal artifact.", status_code=400)
    if artifact.status == "live":
        live = coding_manager.get(artifact.session_id or "")
        if live is not None and live.exit_code is None and live.process.poll() is None:
            raise RestartTerminalError("Coding session is already live.", status_code=409)
    try:
        project = project_from_terminal_artifact(artifact)
    except ToolError as exc:
        raise RestartTerminalError(exc.message, status_code=400) from exc

    try:
        session = await spawn_coding_session(chat_id, project, prompt, settings=settings)
    except RuntimeError as exc:
        raise RestartTerminalError(
            "Could not start opencode. Check that it is installed and configured.",
            status_code=503,
        ) from exc

    if db is not None:
        updated = await reactivate_terminal_artifact(db, artifact.id, session.id)
    else:
        from bark.db.session import AsyncSessionLocal

        async with AsyncSessionLocal() as local_db:
            updated = await reactivate_terminal_artifact(local_db, artifact.id, session.id)
    if updated is None:
        raise RestartTerminalError("Terminal artifact not found.", status_code=404)
    return updated
