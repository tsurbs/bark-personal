"""Shared audio transcription via OpenRouter STT."""

from __future__ import annotations

from pathlib import Path

import httpx

from bark.config import Settings


async def transcribe_audio_file(
    settings: Settings,
    audio_path: Path,
    mime: str = "audio/ogg",
) -> str:
    """Transcribe a local audio file via OpenRouter/OpenAI-compatible STT."""
    suffix = audio_path.suffix or ".ogg"
    filename = f"voice{suffix}"

    async with httpx.AsyncClient(timeout=120) as client:
        with audio_path.open("rb") as audio_file:
            response = await client.post(
                f"{settings.openrouter_base_url}/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings.openrouter_api_key}"},
                data={"model": settings.stt_model},
                files={"file": (filename, audio_file, mime)},
            )
        response.raise_for_status()
        data = response.json()

    return data.get("text", "").strip()
