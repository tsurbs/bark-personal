"""Project folder helpers under workspace/projects."""

from __future__ import annotations

import re
from pathlib import Path

from bark.config import Settings
from bark.tools.errors import ErrorCategory, ToolError

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(name: str) -> str:
    """Turn a human label into a safe projects/ subdirectory name."""
    slug = _SLUG_RE.sub("-", name.strip().lower()).strip("-")
    return (slug[:64] or "project")


def project_dir(settings: Settings, name: str) -> Path:
    return settings.projects_dir / slugify(name)


def ensure_project_dir(settings: Settings, name: str) -> Path:
    path = project_dir(settings, name)
    path.mkdir(parents=True, exist_ok=True)
    return path


def validate_project_name(name: str) -> str:
    slug = slugify(name)
    if slug in {".", ".."}:
        raise ToolError(ErrorCategory.USER_FIXABLE, "Invalid project name.", None)
    return slug


def validate_mount_target(settings: Settings, target: str) -> Path:
    """Resolve target and ensure it lies under an allowed mount root."""
    if not settings.coding_mount_roots:
        raise ToolError(
            ErrorCategory.USER_FIXABLE,
            "No mount roots configured.",
            "Set CODING_MOUNT_ROOTS and bind-mount host directories in docker-compose.",
        )
    resolved = Path(target).expanduser().resolve()
    if not resolved.exists():
        raise ToolError(ErrorCategory.USER_FIXABLE, f"Target path does not exist: {target}", None)
    for root in settings.coding_mount_roots:
        root_path = Path(root).expanduser().resolve()
        try:
            resolved.relative_to(root_path)
            return resolved
        except ValueError:
            continue
    roots = ", ".join(settings.coding_mount_roots)
    raise ToolError(
        ErrorCategory.USER_FIXABLE,
        f"Target must be under a configured mount root ({roots}).",
        None,
    )


def list_project_entries(settings: Settings) -> list[tuple[str, Path]]:
    root = settings.projects_dir
    if not root.is_dir():
        return []
    entries: list[tuple[str, Path]] = []
    for child in sorted(root.iterdir()):
        if child.name.startswith("."):
            continue
        entries.append((child.name, child))
    return entries
