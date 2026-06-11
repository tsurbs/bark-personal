"""Local media ingestion matching Telegram voice/photo/document handlers."""

from __future__ import annotations

from pathlib import Path

import httpx

from bark.config import Settings


async def transcribe_audio_file(path: Path, settings: Settings) -> str:
    """Transcribe a local audio file via OpenRouter STT."""
    async with httpx.AsyncClient(timeout=120) as client:
        with path.open("rb") as audio_file:
            response = await client.post(
                f"{settings.openrouter_base_url}/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings.openrouter_api_key}"},
                data={"model": settings.stt_model},
                files={"file": (path.name, audio_file, "application/octet-stream")},
            )
        response.raise_for_status()
        data = response.json()
    return data.get("text", "").strip()


def build_voice_prompt(transcript: str) -> str:
    return f"[Voice note transcript]\n{transcript}"


def build_image_prompt(path: Path, caption: str | None = None) -> str:
    text = caption or "What's in this image?"
    return f"{text}\n[Image saved at: {path}]"


def build_file_prompt(path: Path, caption: str | None = None) -> str:
    text = caption or f"Process this file: {path.name}"
    return f"{text}\n[File saved at: {path}]"
