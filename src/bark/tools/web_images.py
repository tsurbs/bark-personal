"""Fetch and search for images on the web (no generation)."""

from __future__ import annotations

import mimetypes
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic_ai import RunContext
from pydantic_ai.exceptions import ModelRetry

from bark.agent.deps import AgentDeps
from bark.tools.types import SendFile

_MAX_IMAGE_BYTES = 10 * 1024 * 1024
_USER_AGENT = "Bark/1.0 (personal assistant)"
_EXT_BY_MIME = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


def _normalize_image_url(entry: Any) -> str | None:
    if isinstance(entry, str) and entry.startswith(("http://", "https://")):
        return entry
    if isinstance(entry, dict):
        for key in ("url", "image_url"):
            value = entry.get(key)
            if isinstance(value, str) and value.startswith(("http://", "https://")):
                return value
        return None
    for attr in ("image_url", "url"):
        value = getattr(entry, attr, None)
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            return value
    return None


def _guess_mime_from_bytes(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _guess_mime_from_url(url: str) -> str | None:
    mime, _ = mimetypes.guess_type(urlparse(url).path)
    if mime and mime.startswith("image/"):
        return mime
    return None


def _extension_for_mime(mime: str) -> str:
    return _EXT_BY_MIME.get(mime, ".jpg")


def _collect_firecrawl_image_urls(result: Any) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()

    def add(entry: Any) -> None:
        url = _normalize_image_url(entry)
        if url and url not in seen:
            seen.add(url)
            urls.append(url)

    images = getattr(result, "images", None)
    if images is None and isinstance(result, dict):
        images = result.get("images")

    for entry in images or []:
        add(entry)

    return urls


async def _download_image_bytes(url: str) -> tuple[bytes, str]:
    async with httpx.AsyncClient(
        timeout=30,
        follow_redirects=True,
        headers={"User-Agent": _USER_AGENT},
    ) as client:
        async with client.stream("GET", url) as resp:
            if resp.is_error:
                raise ValueError(f"HTTP {resp.status_code}")

            content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
            if content_type and not content_type.startswith("image/"):
                raise ValueError(f"Not an image ({content_type})")

            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > _MAX_IMAGE_BYTES:
                    raise ValueError("Image exceeds 10 MB limit")
                chunks.append(chunk)

    data = b"".join(chunks)
    if not data:
        raise ValueError("Empty response")

    if not content_type or content_type == "application/octet-stream":
        content_type = _guess_mime_from_bytes(data) or _guess_mime_from_url(url)
    if not content_type or not content_type.startswith("image/"):
        raise ValueError("Could not determine image type")

    return data, content_type


def _save_image_bytes(
    data: bytes,
    content_type: str,
    files_dir: Path,
    filename: str | None = None,
) -> Path:
    ext = _extension_for_mime(content_type)
    out_name = filename or f"web_{uuid.uuid4().hex[:8]}{ext}"
    if not Path(out_name).suffix:
        out_name = f"{out_name}{ext}"

    files_dir.mkdir(parents=True, exist_ok=True)
    out_path = files_dir / out_name
    out_path.write_bytes(data)
    return out_path


async def _download_and_queue(
    ctx: RunContext[AgentDeps],
    url: str,
    *,
    caption: str,
    filename: str | None = None,
) -> SendFile:
    try:
        data, content_type = await _download_image_bytes(url)
        out_path = _save_image_bytes(data, content_type, ctx.deps.settings.files_dir, filename)
    except ValueError as exc:
        raise ModelRetry(f"Could not download image from {url}: {exc}") from exc
    except httpx.HTTPError as exc:
        raise ModelRetry(f"Could not download image from {url}: {exc}") from exc

    send_file = SendFile(path=out_path, caption=caption, as_photo=True)
    ctx.deps.collect_file(send_file)
    return send_file


async def _search_image_urls(settings, query: str) -> list[str]:
    if not settings.firecrawl_api_key:
        return []
    try:
        from firecrawl import AsyncFirecrawl

        client = AsyncFirecrawl(api_key=settings.firecrawl_api_key)
        result = await client.search(query, sources=["images"])
        return _collect_firecrawl_image_urls(result)
    except Exception:
        return []


async def fetch_image(
    ctx: RunContext[AgentDeps],
    url: str,
    caption: str = "",
) -> SendFile:
    """Download an image URL and send it in chat."""
    return await _download_and_queue(ctx, url, caption=caption or "Image from the web")


async def search_images(ctx: RunContext[AgentDeps], query: str) -> SendFile:
    """Search the web for a photo matching a query and send it."""
    settings = ctx.deps.settings
    if not settings.firecrawl_api_key:
        raise ModelRetry("Image search is not configured (set FIRECRAWL_API_KEY).")

    urls = await _search_image_urls(settings, query)
    if not urls:
        raise ModelRetry(
            f"No images found for '{query}'. Try a more specific query or use generate_image."
        )

    errors: list[str] = []
    for url in urls[:8]:
        try:
            return await _download_and_queue(
                ctx,
                url,
                caption=f"Photo: {query[:100]}",
            )
        except ModelRetry as exc:
            errors.append(str(exc))
            continue

    detail = errors[0] if errors else "all downloads failed"
    raise ModelRetry(f"Found images for '{query}' but could not download any ({detail}).")


async def firecrawl_page_images(ctx: RunContext[AgentDeps], url: str) -> str:
    """Deprecated: use firecrawl_fetch with include_images=True."""
    from bark.tools.web import firecrawl_fetch

    return await firecrawl_fetch(ctx, url, include_images=True)
