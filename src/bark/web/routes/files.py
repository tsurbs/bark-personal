"""File upload and download routes."""

from __future__ import annotations

import hashlib
import mimetypes
import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from bark.config import Settings, get_settings
from bark.tools.files import resolve_workspace_file
from bark.web.auth import SessionPayload, require_session

router = APIRouter(tags=["files"])

_MAX_UPLOAD_BYTES = 50 * 1024 * 1024

# Cache of stable file ids → paths (ids are deterministic from path)
_file_registry: dict[str, Path] = {}


class UploadResponse(BaseModel):
    file_id: str
    path: str
    name: str
    mime: str


def _session_dep(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> SessionPayload:
    return require_session(request, settings.web_session_secret)


def guess_file_mime(path: Path) -> str:
    mime, _ = mimetypes.guess_type(path.name)
    return mime or "application/octet-stream"


def content_disposition_type(mime: str) -> str:
    """Stage iframes/img tags need inline disposition; downloads stay attachment."""
    if mime.startswith("image/"):
        return "inline"
    if mime in {"application/pdf", "text/plain"} or mime.startswith(("video/", "audio/")):
        return "inline"
    return "attachment"


def _stable_file_id(resolved: Path) -> str:
    return hashlib.sha256(str(resolved).encode()).hexdigest()[:16]


def _find_file_by_id(file_id: str, settings: Settings) -> Path | None:
    files_dir = settings.files_dir
    if files_dir.is_dir():
        for path in files_dir.iterdir():
            if path.is_file() and _stable_file_id(path.resolve()) == file_id:
                return path.resolve()
    workspace_dir = settings.workspace_dir
    if workspace_dir.is_dir():
        for path in workspace_dir.rglob("*"):
            if path.is_file() and _stable_file_id(path.resolve()) == file_id:
                return path.resolve()
    return None


def public_file_url(path: Path, settings: Settings) -> tuple[str, str]:
    """Return a web-relative URL and MIME type for a local file."""
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"File not found: {path}")

    mime = guess_file_mime(resolved)
    try:
        resolved.relative_to(settings.files_dir.resolve())
        return f"/files/{resolved.name}", mime
    except ValueError:
        pass

    try:
        rel = resolved.relative_to(settings.workspace_dir.resolve())
        return f"/files/{rel.as_posix()}", mime
    except ValueError:
        pass

    for file_id, registered in _file_registry.items():
        if registered.resolve() == resolved:
            return f"/files/{file_id}", mime

    file_id = _stable_file_id(resolved)
    _file_registry[file_id] = resolved
    return f"/files/{file_id}", mime


def _safe_filename(name: str) -> str:
    stem = Path(name).stem if name else "upload"
    stem = re.sub(r"[^\w.-]+", "_", stem) or "upload"
    suffix = Path(name).suffix if name else ""
    return f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"


@router.post("/upload", response_model=UploadResponse)
async def upload_file(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
    session: SessionPayload = Depends(_session_dep),
) -> UploadResponse:
    del session  # auth gate only
    settings.files_dir.mkdir(parents=True, exist_ok=True)
    dest_name = _safe_filename(file.filename or "upload")
    dest_path = settings.files_dir / dest_name

    content = await file.read(_MAX_UPLOAD_BYTES + 1)
    if len(content) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Upload too large")
    dest_path.write_bytes(content)

    file_id = _stable_file_id(dest_path.resolve())
    _file_registry[file_id] = dest_path

    return UploadResponse(
        file_id=file_id,
        path=str(dest_path),
        name=file.filename or dest_name,
        mime=file.content_type or "application/octet-stream",
    )


def lookup_served_file(file_id: str, settings: Settings) -> Path | None:
    """Resolve a /files/{id} request to a local path (registry, then workspace)."""
    path = _file_registry.get(file_id)
    if path is not None and path.exists():
        return path
    found = _find_file_by_id(file_id, settings)
    if found is not None:
        _file_registry[file_id] = found
        return found
    # Fall back to workspace resolution so markdown image references like
    # "chart.png", "files/chart.png", or absolute workspace paths all resolve.
    resolved = resolve_workspace_file(settings, file_id)
    if resolved is None and not file_id.startswith("/"):
        resolved = resolve_workspace_file(settings, f"/{file_id}")
    return resolved


@router.get("/files/{file_id:path}")
async def get_file(
    file_id: str,
    settings: Settings = Depends(get_settings),
    session: SessionPayload = Depends(_session_dep),
) -> FileResponse:
    del session
    path = lookup_served_file(file_id, settings)
    if path is None:
        raise HTTPException(status_code=404, detail="File not found")

    mime = guess_file_mime(path)
    return FileResponse(
        path,
        filename=path.name,
        media_type=mime,
        content_disposition_type=content_disposition_type(mime),
    )
