"""File and S3 tools."""

import asyncio
import mimetypes
from datetime import UTC, datetime
from pathlib import Path

import boto3
from botocore.client import Config
from pydantic_ai import RunContext

from bark.agent.deps import AgentDeps
from bark.tools.types import SendFile


async def send_file(ctx: RunContext[AgentDeps], path: str, caption: str = "") -> SendFile:
    """Queue a local file to be sent to the user in chat."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {path}")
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
        return "S3 is not configured."

    path = Path(file_path)
    if not path.exists():
        return f"File not found: {file_path}"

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
        return f"S3 upload failed: {exc}"
