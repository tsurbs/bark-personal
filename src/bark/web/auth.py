"""Session tokens and single-owner pairing."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass

from fastapi import HTTPException, Request, Response

COOKIE_NAME = "bark_session"
SESSION_TTL_SECONDS = 60 * 60 * 24 * 30  # 30 days


@dataclass(frozen=True)
class SessionPayload:
    chat_id: str
    issued_at: int


def _sign(payload: str, secret: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def create_session_token(chat_id: str, secret: str) -> str:
    issued_at = int(time.time())
    body = f"{chat_id}:{issued_at}"
    return f"{body}:{_sign(body, secret)}"


def parse_session_token(token: str, secret: str) -> SessionPayload | None:
    parts = token.split(":")
    if len(parts) != 3:
        return None
    chat_id, issued_at_str, signature = parts
    body = f"{chat_id}:{issued_at_str}"
    if not hmac.compare_digest(_sign(body, secret), signature):
        return None
    try:
        issued_at = int(issued_at_str)
    except ValueError:
        return None
    if time.time() - issued_at > SESSION_TTL_SECONDS:
        return None
    return SessionPayload(chat_id=chat_id, issued_at=issued_at)


def set_session_cookie(
    response: Response,
    chat_id: str,
    secret: str,
    *,
    secure: bool = False,
) -> None:
    token = create_session_token(chat_id, secret)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=SESSION_TTL_SECONDS,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


def get_session_from_request(request: Request, secret: str) -> SessionPayload | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    return parse_session_token(token, secret)


def require_session(request: Request, secret: str) -> SessionPayload:
    session = get_session_from_request(request, secret)
    if session is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return session


def verify_pairing_code(provided: str, expected: str) -> bool:
    if not expected.strip():
        # Dev mode: accept any non-empty code when pairing code is unset
        return bool(provided.strip())
    return hmac.compare_digest(provided.strip(), expected.strip())


def generate_pairing_code() -> str:
    return secrets.token_hex(3).upper()
