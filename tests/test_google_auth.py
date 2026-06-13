"""Tests for Google OAuth credential loading."""

from __future__ import annotations

import json
from pathlib import Path

from bark.config import Settings
from bark.google_auth import GOOGLE_SCOPES, credentials_configured, load_credentials


def _settings(**overrides) -> Settings:
    values = {
        "TELEGRAM_BOT_TOKEN": "token",
        "OWNER_TELEGRAM_ID": "1",
        "OPENROUTER_API_KEY": "key",
        "DATABASE_URL": "postgresql+asyncpg://bark:bark@localhost/bark",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_credentials_configured_from_env():
    settings = _settings(
        GOOGLE_CLIENT_ID="client-id",
        GOOGLE_CLIENT_SECRET="client-secret",
        GOOGLE_REFRESH_TOKEN="refresh-token",
    )
    assert credentials_configured(settings)


def test_credentials_configured_from_file(tmp_path: Path):
    creds_file = tmp_path / "google-credentials.json"
    creds_file.write_text(
        json.dumps(
            {
                "token": "access",
                "refresh_token": "refresh",
                "token_uri": "https://oauth2.googleapis.com/token",
                "client_id": "id",
                "client_secret": "secret",
                "scopes": list(GOOGLE_SCOPES),
            }
        )
    )
    settings = _settings(GOOGLE_CREDENTIALS_PATH=str(creds_file))
    assert credentials_configured(settings)


def test_load_credentials_from_file(monkeypatch, tmp_path: Path):
    creds_file = tmp_path / "google-credentials.json"
    creds_file.write_text(
        json.dumps(
            {
                "token": "access",
                "refresh_token": "refresh",
                "token_uri": "https://oauth2.googleapis.com/token",
                "client_id": "id",
                "client_secret": "secret",
                "scopes": list(GOOGLE_SCOPES),
            }
        )
    )
    monkeypatch.setattr(
        "bark.google_auth.refresh_credentials",
        lambda creds, persist_path: creds,
    )
    settings = _settings(GOOGLE_CREDENTIALS_PATH=str(creds_file))
    creds = load_credentials(settings)
    assert creds is not None
    assert creds.client_id == "id"
    assert creds.refresh_token == "refresh"


def test_load_credentials_missing_returns_none():
    settings = _settings()
    assert load_credentials(settings) is None


def test_load_credentials_from_env_without_refresh():
    settings = _settings(
        GOOGLE_CLIENT_ID="client-id",
        GOOGLE_CLIENT_SECRET="client-secret",
    )
    assert load_credentials(settings) is None
