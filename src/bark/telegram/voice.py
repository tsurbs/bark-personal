"""Voice note transcription."""

import tempfile
from pathlib import Path

import httpx
from aiogram import Bot
from aiogram.types import Message

from bark.config import Settings


async def transcribe_voice(bot: Bot, message: Message, settings: Settings) -> str:
    """Download a voice note and transcribe it via OpenRouter/OpenAI-compatible STT."""
    if not message.voice:
        raise ValueError("No voice attachment")

    file = await bot.get_file(message.voice.file_id)
    if not file.file_path:
        raise ValueError("Could not resolve voice file path")

    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    await bot.download_file(file.file_path, destination=tmp_path)

    async with httpx.AsyncClient(timeout=120) as client:
        with tmp_path.open("rb") as audio_file:
            response = await client.post(
                f"{settings.openrouter_base_url}/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings.openrouter_api_key}"},
                data={"model": settings.stt_model},
                files={"file": ("voice.ogg", audio_file, "audio/ogg")},
            )
        response.raise_for_status()
        data = response.json()

    tmp_path.unlink(missing_ok=True)
    return data.get("text", "").strip()
