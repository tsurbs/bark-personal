"""Google OAuth credential loading and refresh."""

from __future__ import annotations

import json
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from bark.config import Settings

GOOGLE_SCOPES = (
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
)

TOKEN_URI = "https://oauth2.googleapis.com/token"


def credentials_configured(settings: Settings) -> bool:
    if settings.google_credentials_path and Path(settings.google_credentials_path).exists():
        return True
    return bool(
        settings.google_client_id
        and settings.google_client_secret
        and settings.google_refresh_token
    )


def load_credentials(settings: Settings) -> Credentials | None:
    path = settings.google_credentials_path
    if path:
        creds_path = Path(path)
        if creds_path.exists():
            data = json.loads(creds_path.read_text())
            creds = Credentials.from_authorized_user_info(data, GOOGLE_SCOPES)
            return refresh_credentials(creds, creds_path)

    if (
        settings.google_client_id
        and settings.google_client_secret
        and settings.google_refresh_token
    ):
        creds = Credentials(
            token=None,
            refresh_token=settings.google_refresh_token,
            token_uri=TOKEN_URI,
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret,
            scopes=list(GOOGLE_SCOPES),
        )
        persist = Path(path) if path else None
        return refresh_credentials(creds, persist)

    return None


def refresh_credentials(
    creds: Credentials,
    persist_path: Path | None = None,
) -> Credentials:
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        if persist_path is not None:
            persist_path.parent.mkdir(parents=True, exist_ok=True)
            persist_path.write_text(creds.to_json())
    return creds


def run_oauth_flow(client_secrets_path: Path, output_path: Path) -> Credentials:
    flow = InstalledAppFlow.from_client_secrets_file(
        str(client_secrets_path),
        list(GOOGLE_SCOPES),
    )
    creds = flow.run_local_server(port=0)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(creds.to_json())
    return creds


def export_env_credentials_to_file(settings: Settings, output_path: Path) -> Credentials:
    if not (
        settings.google_client_id
        and settings.google_client_secret
        and settings.google_refresh_token
    ):
        raise ValueError(
            "Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, and GOOGLE_REFRESH_TOKEN first."
        )
    creds = Credentials(
        token=None,
        refresh_token=settings.google_refresh_token,
        token_uri=TOKEN_URI,
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        scopes=list(GOOGLE_SCOPES),
    )
    creds = refresh_credentials(creds, output_path)
    return creds
