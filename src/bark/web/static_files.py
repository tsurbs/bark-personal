"""Serve the built SvelteKit PWA from FastAPI (same origin for API + WebSocket)."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

logger = logging.getLogger(__name__)


def mount_web_ui(app: FastAPI, static_dir: Path) -> bool:
    """Mount the SPA at `/` when a production build is present."""
    if not static_dir.is_dir():
        return False
    if not (static_dir / "index.html").is_file():
        logger.warning("WEB_STATIC_DIR=%s exists but index.html is missing", static_dir)
        return False
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="web-ui")
    logger.info("Serving web UI from %s", static_dir)
    return True
