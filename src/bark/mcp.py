"""Optional MCP server connections (persistent at startup)."""

from __future__ import annotations

import logging
from pathlib import Path

from pydantic_ai.mcp import load_mcp_toolsets

from bark.config import Settings

logger = logging.getLogger(__name__)

# None = not yet loaded; [] = loaded with no toolsets (or failed quietly).
_mcp_toolsets: list | None = None


def load_mcp_toolsets_from_settings(settings: Settings) -> list:
    """Load MCP toolsets from config file once at startup."""
    global _mcp_toolsets
    if _mcp_toolsets is not None:
        return _mcp_toolsets

    _mcp_toolsets = []
    path = settings.mcp_config_path
    if path is None:
        return _mcp_toolsets

    resolved = Path(path)
    if not resolved.is_file():
        logger.debug("MCP config not loaded (%s is not a file)", resolved)
        return _mcp_toolsets

    try:
        _mcp_toolsets = load_mcp_toolsets(resolved)
        logger.info("Loaded %d MCP toolset(s) from %s", len(_mcp_toolsets), resolved)
    except Exception:
        logger.debug("MCP config at %s could not be loaded", resolved, exc_info=True)
        _mcp_toolsets = []
    return _mcp_toolsets
