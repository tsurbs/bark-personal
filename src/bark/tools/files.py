"""File and S3 tools."""

import asyncio
import mimetypes
from datetime import UTC, datetime
from pathlib import Path

import boto3
from botocore.client import Config
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.config import Settings
from bark.tools.errors import (
    ErrorCategory,
    ToolError,
    classify_exception,
    format_tool_error_for_agent,
    tool_error,
)
from bark.tools.types import SendFile


def _is_under_workspace(path: Path, workspace: Path) -> bool:
    try:
        path.resolve().relative_to(workspace.resolve())
        return True
    except ValueError:
        return False


def _try_candidate(candidate: Path, workspace: Path) -> Path | None:
    if candidate.is_file():
        resolved = candidate.resolve()
        if _is_under_workspace(resolved, workspace):
            return resolved
    return None


def _normalize_stem(stem: str) -> str:
    """Normalize stems so sf-trip-poster matches sf_trip_poster_abc123."""
    return stem.lower().replace("-", "_")


def _stem_matches(requested: str, candidate: str) -> bool:
    requested_norm = _normalize_stem(requested)
    candidate_norm = _normalize_stem(candidate)
    return candidate_norm == requested_norm or candidate_norm.startswith(f"{requested_norm}_")


def resolve_workspace_file(settings: Settings, path: str) -> Path | None:
    """Resolve a user/agent path to a file under the workspace."""
    workspace = settings.workspace_dir.resolve()
    files_dir = settings.files_dir.resolve()
    raw = Path(path).expanduser()
    normalized = path.replace("\\", "/").lstrip("/")

    candidates: list[Path] = [
        raw,
        settings.workspace_dir / path,
        settings.files_dir / path,
        settings.files_dir / raw.name,
    ]
    if normalized.startswith("files/"):
        candidates.append(settings.files_dir / normalized.removeprefix("files/"))

    for candidate in candidates:
        found = _try_candidate(candidate, workspace)
        if found is not None:
            return found

    if not files_dir.is_dir():
        return None

    stem = raw.stem
    suffix = raw.suffix.lower()
    for entry in files_dir.iterdir():
        if not entry.is_file():
            continue
        if suffix and entry.suffix.lower() != suffix:
            continue
        if _stem_matches(stem, entry.stem):
            found = _try_candidate(entry, workspace)
            if found is not None:
                return found

    return None


def _files_dir_hint(settings: Settings, *, limit: int = 10) -> str:
    files_dir = settings.files_dir
    if not files_dir.is_dir():
        return "No files in workspace yet."
    names = sorted(p.name for p in files_dir.iterdir() if p.is_file())[:limit]
    if not names:
        return "No files in workspace yet."
    listing = ", ".join(names)
    extra = ""
    total = sum(1 for p in files_dir.iterdir() if p.is_file())
    if total > limit:
        extra = f" (and {total - limit} more)"
    return f"Files in {files_dir}: {listing}{extra}"


async def send_file(ctx: RunContext[AgentDeps], path: str, caption: str = "") -> SendFile:
    """Attach something to this reply so it appears in the chat thread with your message.

    Use when the user should see it while reading the conversation — alongside your
    text, not in a separate panel. Available on every surface.
    """
    settings = ctx.deps.settings
    file_path = resolve_workspace_file(settings, path)
    if file_path is None:
        listing = _files_dir_hint(settings)
        raise ToolError(
            ErrorCategory.USER_FIXABLE,
            f"File not found: {path}.",
            f"{listing} Use exact path from list_files or files/ prefix.",
        )
    as_photo = file_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp"}
    send = SendFile(path=file_path, caption=caption, as_photo=as_photo)
    ctx.deps.collect_file(send)
    return send


async def list_files(ctx: RunContext[AgentDeps], limit: int = 50) -> str:
    """List previously created or received files (generated images, uploads, workspace outputs).

    Files are kept in the persistent workspace, so you can re-send any of them
    later with send_file. Returns paths sorted by most recently modified.
    """
    workspace = Path(ctx.deps.settings.workspace_dir)
    if not workspace.exists():
        return "No files yet."

    entries = sorted(
        (p for p in workspace.rglob("*") if p.is_file() and not p.name.startswith(".")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[:limit]
    if not entries:
        return "No files yet."

    lines = []
    for p in entries:
        stat = p.stat()
        modified = datetime.fromtimestamp(stat.st_mtime, tz=UTC).strftime("%Y-%m-%d %H:%M")
        lines.append(f"{p} ({stat.st_size} bytes, modified {modified} UTC)")
    return "\n".join(lines)


async def upload_to_s3(
    ctx: RunContext[AgentDeps],
    file_path: str,
    object_name: str | None = None,
) -> str:
    """Upload a local file to S3-compatible storage and return a shareable URL."""
    settings = ctx.deps.settings
    if not all([settings.s3_access_key_id, settings.s3_secret_access_key, settings.s3_bucket_name]):
        return tool_error(
            ErrorCategory.BACKEND,
            "S3 is not configured.",
            "Tell the user to set S3 credentials; do not retry.",
        )

    path = resolve_workspace_file(settings, file_path)
    if path is None:
        listing = _files_dir_hint(settings)
        return tool_error(
            ErrorCategory.USER_FIXABLE,
            f"File not found: {file_path}.",
            f"{listing} Use exact path from list_files.",
        )

    key = object_name or path.name
    content_type, _ = mimetypes.guess_type(str(path))
    extra_args = {"ContentType": content_type} if content_type else {}

    def _upload():
        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        with path.open("rb") as fh:
            client.put_object(Bucket=settings.s3_bucket_name, Key=key, Body=fh.read(), **extra_args)
        if settings.s3_public_url_base:
            return f"{settings.s3_public_url_base.rstrip('/')}/{key}"
        return client.generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.s3_bucket_name, "Key": key},
            ExpiresIn=604800,
        )

    try:
        url = await asyncio.to_thread(_upload)
        return f"Uploaded to S3: {url}"
    except Exception as exc:
        return format_tool_error_for_agent(classify_exception(exc, tool_name="upload_to_s3"))
