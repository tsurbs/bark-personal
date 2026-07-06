"""Approval resolve REST endpoint (for push notification actions)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from bark.config import Settings, get_settings
from bark.web.approval import WebApprovalManager
from bark.web.auth import SessionPayload, require_session

router = APIRouter(prefix="/approval", tags=["approval"])

_approval_manager: WebApprovalManager | None = None


def set_approval_manager(manager: WebApprovalManager) -> None:
    global _approval_manager
    _approval_manager = manager


def get_approval_manager() -> WebApprovalManager:
    if _approval_manager is None:
        raise RuntimeError("WebApprovalManager not initialized")
    return _approval_manager


class ResolveRequest(BaseModel):
    approved: bool


def _session_dep(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> SessionPayload:
    return require_session(request, settings.web_session_secret)


@router.post("/{approval_id}/resolve")
async def resolve_approval(
    approval_id: str,
    body: ResolveRequest,
    session: SessionPayload = Depends(_session_dep),
) -> dict[str, bool]:
    manager = get_approval_manager()
    ok = await manager.resolve(approval_id, body.approved, session.chat_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Approval not found or already resolved")
    return {"ok": True}
