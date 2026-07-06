"""Locate the opencode binary across install layouts."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from bark.config import Settings


def resolve_opencode_command(settings: Settings) -> str:
    """Return an executable path for opencode, or raise RuntimeError."""
    configured = settings.coding_opencode_command.strip() or "opencode"
    candidates: list[Path] = []

    path = Path(configured).expanduser()
    if path.is_file() and os.access(path, os.X_OK):
        return str(path.resolve())

    if "/" in configured or path.suffix:
        candidates.append(path)
    else:
        found = shutil.which(configured)
        if found:
            return found

    home = Path.home()
    candidates.extend(
        [
            home / ".opencode" / "bin" / "opencode",
            home / ".local" / "bin" / "opencode",
            Path("/root/.opencode/bin/opencode"),
            Path("/root/.local/bin/opencode"),
        ]
    )

    for candidate in candidates:
        resolved = candidate.expanduser()
        if resolved.is_file() and os.access(resolved, os.X_OK):
            return str(resolved.resolve())

    found = shutil.which("opencode")
    if found:
        return found

    raise RuntimeError(
        "opencode not found. Install it (curl -fsSL https://opencode.ai/install | bash) "
        "or set CODING_OPENCODE_COMMAND to the full binary path."
    )
