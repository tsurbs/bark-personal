"""Image generation tools."""

from __future__ import annotations

import base64
import mimetypes
import re
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic_ai import RunContext
from pydantic_ai.exceptions import ModelRetry

from bark.agent.deps import AgentDeps
from bark.tools.types import SendFile

_IMAGE_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def _is_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _guess_image_mime(path: Path) -> str:
    mime, _ = mimetypes.guess_type(path.name)
    if mime and mime.startswith("image/"):
        return mime
    return _IMAGE_MIME_BY_SUFFIX.get(path.suffix.lower(), "image/png")


def _image_source_to_url(source: str) -> str:
    """Return an OpenRouter-compatible image URL (http(s) or data URI)."""
    if _is_http_url(source):
        return source

    path = Path(source).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"Input image not found: {source}")

    mime = _guess_image_mime(path)
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _build_user_content(prompt: str, input_images: list[str] | None) -> str | list[dict[str, Any]]:
    if not input_images:
        return prompt

    content: list[dict[str, Any]] = []
    for source in input_images:
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": _image_source_to_url(source)},
            }
        )
    content.append({"type": "text", "text": prompt})
    return content


def _build_image_config(
    aspect_ratio: str | None,
    image_size: str | None,
) -> dict[str, str] | None:
    config: dict[str, str] = {}
    if aspect_ratio:
        config["aspect_ratio"] = aspect_ratio
    if image_size:
        config["image_size"] = image_size
    return config or None


def _extract_output_image_data_url(message: dict[str, Any]) -> str | None:
    images = message.get("images", [])
    if images:
        return images[0].get("image_url", {}).get("url", "")

    content = message.get("content") or ""
    if "data:image" in content:
        match = re.search(r"(data:image/[\w+]+;base64,[A-Za-z0-9+/=\s]+)", content)
        if match:
            return match.group(1)
    return None


def _format_api_error(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        text = resp.text.strip()
        return text[:500] if text else resp.reason_phrase

    error = body.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error)
    if isinstance(error, str):
        return error
    return str(body)[:500]


def _save_data_url_to_file(
    data_url: str, filename: str | None, files_dir: Path
) -> tuple[Path, str]:
    if "base64," not in data_url:
        raise ValueError("Model did not return an image.")

    header, b64_data = data_url.split("base64,", 1)
    fmt_match = re.search(r"image/([\w+]+)", header)
    img_format = fmt_match.group(1) if fmt_match else "png"
    ext = img_format.replace("+", "")
    out_name = filename or f"generated_{uuid.uuid4().hex[:8]}.{ext}"
    if not Path(out_name).suffix:
        out_name = f"{out_name}.{ext}"

    files_dir.mkdir(parents=True, exist_ok=True)
    out_path = files_dir / out_name
    out_path.write_bytes(base64.b64decode(b64_data))
    return out_path, ext


async def generate_image(
    ctx: RunContext[AgentDeps],
    prompt: str,
    input_images: list[str] | None = None,
    aspect_ratio: str | None = None,
    image_size: str | None = None,
    filename: str | None = None,
) -> SendFile:
    """Generate or edit an image from a text prompt.

    For real photos from the web, prefer search_images or fetch_image instead.
    Use input_images for image-to-image workflows: editing, style transfer, or
    combining multiple reference images. Each entry may be a local file path or
    an http(s) URL. When the user sends a photo, pass the saved path from their
    message (e.g. ``[Image saved at: ...]``).

    aspect_ratio accepts values like 1:1, 16:9, 9:16. image_size accepts 1K,
    2K, or 4K when supported by the configured model.
    """
    settings = ctx.deps.settings
    try:
        user_content = _build_user_content(prompt, input_images)
    except FileNotFoundError as exc:
        raise ModelRetry(str(exc)) from exc

    payload: dict[str, Any] = {
        "model": settings.image_model,
        "modalities": ["text", "image"],
        "messages": [{"role": "user", "content": user_content}],
    }
    image_config = _build_image_config(aspect_ratio, image_size)
    if image_config:
        payload["image_config"] = image_config

    try:
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                f"{settings.openrouter_base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {settings.openrouter_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
    except httpx.HTTPError as exc:
        raise ModelRetry(f"Image generation request failed: {exc}") from exc

    if resp.is_error:
        raise ModelRetry(
            f"Image generation API error ({resp.status_code}): {_format_api_error(resp)}"
        )

    data = resp.json()
    message = data["choices"][0]["message"]
    data_url = _extract_output_image_data_url(message)
    if not data_url:
        raise ModelRetry(
            "Model did not return an image. Try simplifying the prompt or adjusting parameters."
        )

    try:
        out_path, _ext = _save_data_url_to_file(data_url, filename, settings.files_dir)
    except ValueError as exc:
        raise ModelRetry(str(exc)) from exc
    caption_prompt = prompt[:100]
    if input_images:
        caption_prompt = f"{caption_prompt} (from {len(input_images)} input image(s))"
    send_file = SendFile(path=out_path, caption=f"Generated: {caption_prompt}", as_photo=True)
    ctx.deps.collect_file(send_file)
    return send_file
