"""Tests for workspace file path resolution."""

from __future__ import annotations

from pathlib import Path

import pytest

from bark.config import Settings
from bark.tools.files import resolve_workspace_file


def _settings(workspace: Path) -> Settings:
    return Settings(
        TELEGRAM_BOT_TOKEN="token",
        OWNER_TELEGRAM_ID=1,
        OPENROUTER_API_KEY="key",
        DATABASE_URL="postgresql+asyncpg://bark:bark@localhost/bark",
        WORKSPACE_DIR=str(workspace),
    )


def test_bare_filename_resolves_uuid_suffixed_file(tmp_path: Path):
    settings = _settings(tmp_path)
    files_dir = settings.files_dir
    files_dir.mkdir(parents=True)
    actual = files_dir / "sf_trip_poster_a1b2c3d4.png"
    actual.write_bytes(b"png")

    resolved = resolve_workspace_file(settings, "sf_trip_poster.png")
    assert resolved == actual.resolve()


def test_files_prefix_path_resolves(tmp_path: Path):
    settings = _settings(tmp_path)
    files_dir = settings.files_dir
    files_dir.mkdir(parents=True)
    actual = files_dir / "sin_graph_abc12345.png"
    actual.write_bytes(b"png")

    resolved = resolve_workspace_file(settings, "files/sin_graph.png")
    assert resolved == actual.resolve()


def test_exact_absolute_path_inside_workspace(tmp_path: Path):
    settings = _settings(tmp_path)
    files_dir = settings.files_dir
    files_dir.mkdir(parents=True)
    actual = files_dir / "report.pdf"
    actual.write_bytes(b"pdf")

    resolved = resolve_workspace_file(settings, str(actual))
    assert resolved == actual.resolve()


def test_path_outside_workspace_rejected(tmp_path: Path):
    settings = _settings(tmp_path)
    settings.files_dir.mkdir(parents=True)
    outside = tmp_path.parent / "outside.txt"
    outside.write_text("secret")

    assert resolve_workspace_file(settings, str(outside)) is None


def test_fuzzy_match_requires_matching_suffix(tmp_path: Path):
    settings = _settings(tmp_path)
    files_dir = settings.files_dir
    files_dir.mkdir(parents=True)
    (files_dir / "chart_abc12345.png").write_bytes(b"png")

    assert resolve_workspace_file(settings, "chart.pdf") is None


def test_hyphenated_name_resolves_underscored_file(tmp_path: Path):
    settings = _settings(tmp_path)
    files_dir = settings.files_dir
    files_dir.mkdir(parents=True)
    actual = files_dir / "sf_hero_shot_a1b2c3d4.png"
    actual.write_bytes(b"png")

    resolved = resolve_workspace_file(settings, "sf-hero-shot.png")
    assert resolved == actual.resolve()


@pytest.mark.asyncio
async def test_send_file_uses_resolver(tmp_path: Path):
    from unittest.mock import MagicMock

    from bark.tools.files import send_file

    settings = _settings(tmp_path)
    files_dir = settings.files_dir
    files_dir.mkdir(parents=True)
    actual = files_dir / "poster_deadbeef.png"
    actual.write_bytes(b"png")

    ctx = MagicMock()
    ctx.deps.settings = settings
    ctx.deps.collect_file = MagicMock()

    result = await send_file(ctx, "poster.png")
    assert result.path == actual.resolve()
    ctx.deps.collect_file.assert_called_once()
