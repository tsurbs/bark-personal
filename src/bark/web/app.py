"""FastAPI application — WebSocket, REST, auth, push."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import tempfile
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import (
    Depends,
    FastAPI,
    File,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from bark.agent.deps import StageArtifact
from bark.artifacts.store import (
    artifact_payload,
    delete_artifact,
    find_artifact_by_session,
    get_artifact,
    rename_artifact,
    set_artifact_status,
    set_pinned,
    update_artifact_body,
)
from bark.coding.restart import RestartTerminalError, restart_terminal_artifact
from bark.coding.sessions import coding_manager
from bark.coding.terminal import strip_ansi
from bark.config import Settings, get_settings
from bark.conversation.llm_debug import TurnLlmDebugTracker, should_track_llm_debug
from bark.conversation.timing import TurnTimer
from bark.conversation.tokens import TurnTokenTracker, should_track_turn_tokens
from bark.conversation.turn import handle_agent_turn
from bark.db.session import get_db
from bark.mcp import load_mcp_toolsets_from_settings
from bark.memory.store import get_or_create_chat, get_or_create_web_chat
from bark.scheduler import load_pending_reminders, start_scheduler
from bark.tools.types import SendFile
from bark.web.approval import WebApprovalManager
from bark.web.auth import (
    SessionPayload,
    clear_session_cookie,
    create_session_token,
    get_session_from_request,
    require_session,
    set_session_cookie,
    verify_pairing_code,
)
from bark.web.message_meta import append_message_attachments, save_artifact_message
from bark.web.push import delete_push_subscription, multi_surface_notify, save_push_subscription
from bark.web.routes import approval as approval_routes
from bark.web.routes import artifacts as artifacts_routes
from bark.web.routes import files as files_routes
from bark.web.routes import messages as messages_routes
from bark.web.routes import threads as threads_routes
from bark.web.routes.files import public_file_url
from bark.web.static_files import mount_web_ui
from bark.web.streaming import make_ws_callbacks
from bark.web.transcribe import transcribe_audio_file
from bark.web.turns import cancel_turn, release_turn, try_acquire_turn
from bark.web.ws import manager

logger = logging.getLogger(__name__)

_SCROLLBACK_BODY_MAX = 20_000

approval_manager = WebApprovalManager()


class PairRequest(BaseModel):
    code: str


class PairResponse(BaseModel):
    chat_id: str
    ok: bool
    token: str


class PushSubscribeBody(BaseModel):
    subscription: dict


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    approval_routes.set_approval_manager(approval_manager)
    load_mcp_toolsets_from_settings(settings)

    async def notify(chat_db_id: str, text: str) -> None:
        await multi_surface_notify(chat_db_id, text, settings)

    async def on_coding_output(chat_id: str, session_id: str, data: bytes) -> None:
        await manager.emit(
            chat_id,
            "coding.output",
            session_id=session_id,
            data=base64.b64encode(data).decode("ascii"),
        )

    async def on_coding_exit(chat_id: str, session_id: str, code: int) -> None:
        await _persist_terminal_artifact_on_exit(chat_id, session_id)
        await manager.emit(chat_id, "coding.exit", session_id=session_id, code=code)

    async def on_coding_started(
        chat_id: str, session_id: str, project: str, path: str
    ) -> None:
        await manager.emit(
            chat_id,
            "coding.started",
            session_id=session_id,
            project=project,
            path=path,
        )

    coding_manager.set_callbacks(
        on_output=on_coding_output,
        on_exit=on_coding_exit,
        on_started=on_coding_started,
    )

    await _mark_stale_live_terminals_ended()

    scheduler = start_scheduler(notify, settings)
    await load_pending_reminders()
    logger.info("Bark web server started (port=%s)", settings.web_port)
    yield
    scheduler.shutdown(wait=False)


def create_app() -> FastAPI:
    app = FastAPI(title="Bark", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(threads_routes.router)
    app.include_router(messages_routes.router)
    app.include_router(artifacts_routes.router)
    app.include_router(files_routes.router)
    app.include_router(approval_routes.router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/.well-known/assetlinks.json")
    async def assetlinks(settings: Settings = Depends(get_settings)) -> list[dict[str, Any]]:
        if not settings.web_assetlinks_package or not settings.web_assetlinks_fingerprint:
            return []
        return [
            {
                "relation": ["delegate_permission/common.handle_all_urls"],
                "target": {
                    "namespace": "android_app",
                    "package_name": settings.web_assetlinks_package,
                    "sha256_cert_fingerprints": [settings.web_assetlinks_fingerprint],
                },
            }
        ]

    @app.post("/auth/pair", response_model=PairResponse)
    async def pair(
        payload: PairRequest,
        response: Response,
        db: AsyncSession = Depends(get_db),
        settings: Settings = Depends(get_settings),
    ) -> PairResponse:
        if not verify_pairing_code(payload.code, settings.web_pairing_code):
            from fastapi import HTTPException

            raise HTTPException(status_code=401, detail="Invalid pairing code")
        chat = await get_or_create_web_chat(db)
        token = create_session_token(chat.id, settings.web_session_secret)
        set_session_cookie(
            response,
            chat.id,
            settings.web_session_secret,
            secure=settings.web_secure_cookies,
        )
        return PairResponse(chat_id=chat.id, ok=True, token=token)

    @app.post("/auth/logout")
    async def logout(response: Response) -> dict[str, bool]:
        clear_session_cookie(response)
        return {"ok": True}

    @app.get("/auth/session")
    async def session_info(
        request: Request,
        settings: Settings = Depends(get_settings),
    ) -> dict[str, str | bool]:
        session = get_session_from_request(request, settings.web_session_secret)
        if session is None:
            return {"authenticated": False}
        token = create_session_token(session.chat_id, settings.web_session_secret)
        return {"authenticated": True, "chat_id": session.chat_id, "token": token}

    def _session_dep(
        request: Request,
        settings: Settings = Depends(get_settings),
    ) -> SessionPayload:
        return require_session(request, settings.web_session_secret)

    @app.post("/push/subscribe")
    async def push_subscribe(
        payload: PushSubscribeBody,
        db: AsyncSession = Depends(get_db),
        session: SessionPayload = Depends(_session_dep),
    ) -> dict[str, str]:
        sub = await save_push_subscription(db, session.chat_id, payload.subscription)
        return {"id": sub.id}

    @app.delete("/push/subscribe")
    async def push_unsubscribe(
        request: Request,
        db: AsyncSession = Depends(get_db),
        session: SessionPayload = Depends(_session_dep),
    ) -> dict[str, bool]:
        body = await request.json()
        endpoint = body.get("endpoint", "")
        ok = await delete_push_subscription(db, session.chat_id, endpoint)
        return {"ok": ok}

    @app.get("/push/vapid-public-key")
    async def vapid_public_key(settings: Settings = Depends(get_settings)) -> dict[str, str]:
        return {"publicKey": settings.web_push_vapid_public_key}

    @app.post("/transcribe")
    async def transcribe(
        file: UploadFile = File(...),
        settings: Settings = Depends(get_settings),
        session: SessionPayload = Depends(_session_dep),
    ) -> dict[str, str]:
        del session
        suffix = Path(file.filename or "voice.webm").suffix or ".webm"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp_path = Path(tmp.name)
        tmp_path.write_bytes(await file.read())
        try:
            text = await transcribe_audio_file(
                settings,
                tmp_path,
                mime=file.content_type or "audio/webm",
            )
        finally:
            tmp_path.unlink(missing_ok=True)
        return {"text": text}

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        settings = get_settings()
        token = websocket.cookies.get("bark_session") or websocket.query_params.get("token")
        if not token:
            await websocket.accept()
            await websocket.close(code=4401)
            return
        from bark.web.auth import parse_session_token

        session = parse_session_token(token, settings.web_session_secret)
        if session is None:
            await websocket.accept()
            await websocket.close(code=4401)
            return

        chat_id = session.chat_id
        await manager.connect(chat_id, websocket)

        try:
            while True:
                raw = await websocket.receive_text()
                await _handle_ws_frame(websocket, chat_id, raw, settings)
        except WebSocketDisconnect:
            pass
        except RuntimeError:
            logger.debug("WebSocket receive after disconnect", exc_info=True)
        finally:
            manager.disconnect(chat_id, websocket)

    settings = get_settings()
    if settings.web_static_dir is not None:
        mount_web_ui(app, settings.web_static_dir)

    return app


async def _persist_terminal_artifact_on_exit(chat_id: str, session_id: str) -> None:
    from bark.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        artifact = await find_artifact_by_session(db, session_id)
        if artifact is None:
            return
        scrollback = coding_manager.scrollback(session_id)
        body = strip_ansi(scrollback)
        if len(body) > _SCROLLBACK_BODY_MAX:
            body = body[-_SCROLLBACK_BODY_MAX:]
        updated = await set_artifact_status(db, artifact.id, "ended", body=body)
        if updated is not None:
            await manager.emit(
                chat_id,
                "artifact.status",
                artifact_id=updated.id,
                status="ended",
                body=body,
                thread_id=updated.thread_id,
            )


async def _mark_stale_live_terminals_ended() -> None:
    """Mark terminal artifacts live in DB but missing from memory as ended."""
    from sqlalchemy import select

    from bark.db.models import Artifact
    from bark.db.session import AsyncSessionLocal

    live_ids = coding_manager.live_session_ids()
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Artifact).where(
                Artifact.kind == "terminal",
                Artifact.status == "live",
            )
        )
        for artifact in result.scalars():
            if artifact.session_id and artifact.session_id in live_ids:
                continue
            await set_artifact_status(db, artifact.id, "ended", body=artifact.body or "")


async def _reconcile_missing_coding_session(
    websocket: WebSocket,
    chat_id: str,
    session_id: str,
) -> None:
    """Tell the client a live terminal artifact is dead when the PTY is gone."""
    from bark.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        artifact = await find_artifact_by_session(db, session_id)
        if artifact is None or artifact.chat_id != chat_id:
            return
        if artifact.status != "live":
            if artifact.status == "ended":
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "coding.exit",
                            "session_id": session_id,
                            "code": -1,
                        }
                    )
                )
            return
        updated = await set_artifact_status(db, artifact.id, "ended", body=artifact.body or "")
        if updated is None:
            return
        await manager.emit(
            chat_id,
            "artifact.status",
            artifact_id=updated.id,
            status="ended",
            body=updated.body,
            thread_id=updated.thread_id,
        )
        await websocket.send_text(
            json.dumps(
                {
                    "type": "coding.exit",
                    "session_id": session_id,
                    "code": -1,
                }
            )
        )


async def _handle_ws_frame(
    websocket: WebSocket,
    chat_id: str,
    raw: str,
    settings: Settings,
) -> None:
    try:
        frame = json.loads(raw)
    except json.JSONDecodeError:
        await websocket.send_text(json.dumps({"type": "error", "text": "Invalid JSON"}))
        return

    frame_type = frame.get("type")
    if frame_type == "approval.resolve":
        approval_id = frame.get("id", "")
        approved = bool(frame.get("approved"))
        await approval_manager.resolve(approval_id, approved)
        return

    if frame_type == "turn.cancel":
        turn_id = frame.get("turn_id", "")
        cancel_turn(chat_id, turn_id)
        return

    if frame_type == "thread.new":
        from bark.db.session import AsyncSessionLocal
        from bark.memory.store import start_new_thread_fast, summarize_thread_background

        async with AsyncSessionLocal() as db:
            chat = await get_or_create_chat(db, chat_id)
            chat, old_thread_id = await start_new_thread_fast(db, chat)
            await manager.emit(chat_id, "thread.switched", thread_id=chat.thread_id)
        if old_thread_id:
            asyncio.create_task(
                summarize_thread_background(settings, chat_id, old_thread_id)
            )
        return

    if frame_type == "thread.switch":
        thread_id = frame.get("thread_id", "")
        from bark.db.session import AsyncSessionLocal

        async with AsyncSessionLocal() as db:
            chat = await get_or_create_chat(db, chat_id)
            chat.thread_id = thread_id
            await db.commit()
            await manager.emit(chat_id, "thread.switched", thread_id=thread_id)
        return

    if frame_type == "coding.input":
        await _handle_coding_input(chat_id, frame)
        return

    if frame_type == "coding.resize":
        await _handle_coding_resize(chat_id, frame)
        return

    if frame_type == "coding.stop":
        await _handle_coding_stop(chat_id, frame)
        return

    if frame_type == "coding.attach":
        await _handle_coding_attach(websocket, chat_id, frame)
        return

    if frame_type == "coding.restart":
        await _handle_coding_restart(chat_id, frame, settings)
        return

    if frame_type == "artifact.edit":
        await _handle_artifact_edit(chat_id, frame)
        return

    if frame_type == "artifact.rename":
        await _handle_artifact_rename(chat_id, frame)
        return

    if frame_type == "artifact.pin":
        await _handle_artifact_pin(chat_id, frame)
        return

    if frame_type == "artifact.delete":
        await _handle_artifact_delete(chat_id, frame)
        return

    if frame_type != "message":
        await websocket.send_text(
            json.dumps({"type": "error", "text": f"Unknown frame: {frame_type}"})
        )
        return

    asyncio.create_task(_run_agent_turn(chat_id, frame, settings))


def _stage_artifact_payload(artifact: StageArtifact, row) -> dict:
    if row is not None:
        return artifact_payload(row)
    return {
        "id": artifact.id,
        "kind": artifact.kind,
        "title": artifact.title,
        "status": artifact.status,
        "body": artifact.body,
        "url": artifact.url,
        "mime": artifact.mime,
        "session_id": artifact.session_id,
        "project": None,
        "version": artifact.version,
        "pinned": False,
        "created_at": "",
        "updated_at": "",
    }


async def _emit_stage_artifact(
    db: AsyncSession,
    chat: Any,
    chat_id: str,
    artifact: StageArtifact,
    *,
    turn_id: str,
    thread_id: str,
) -> None:
    msg = await save_artifact_message(db, chat, artifact)
    row = await get_artifact(db, artifact.id)
    payload = _stage_artifact_payload(artifact, row)
    if artifact.updated:
        await manager.emit(
            chat_id,
            "artifact.updated",
            artifact=payload,
            author="agent",
            message_id=msg.id,
            turn_id=turn_id,
            thread_id=thread_id,
        )
    else:
        await manager.emit(
            chat_id,
            "artifact.created",
            artifact=payload,
            message_id=msg.id,
            turn_id=turn_id,
            thread_id=thread_id,
        )


async def _artifact_for_chat(
    db: AsyncSession,
    chat_id: str,
    artifact_id: str,
):
    row = await get_artifact(db, artifact_id)
    if row is None or row.chat_id != chat_id:
        return None
    return row


async def _broadcast_artifact_updated(
    chat_id: str,
    row,
    *,
    author: str,
) -> None:
    await manager.emit(
        chat_id,
        "artifact.updated",
        artifact=artifact_payload(row),
        author=author,
        message_id=None,
        turn_id=None,
        thread_id=row.thread_id,
    )


async def _handle_artifact_edit(chat_id: str, frame: dict[str, Any]) -> None:
    artifact_id = frame.get("artifact_id", "")
    body = frame.get("body", "")
    from bark.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        row = await _artifact_for_chat(db, chat_id, artifact_id)
        if row is None:
            return
        updated = await update_artifact_body(db, artifact_id, body=body, author="user")
        if updated is not None:
            await _broadcast_artifact_updated(chat_id, updated, author="user")


async def _handle_artifact_rename(chat_id: str, frame: dict[str, Any]) -> None:
    artifact_id = frame.get("artifact_id", "")
    title = frame.get("title", "")
    from bark.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        row = await _artifact_for_chat(db, chat_id, artifact_id)
        if row is None:
            return
        updated = await rename_artifact(db, artifact_id, title)
        if updated is not None:
            await _broadcast_artifact_updated(chat_id, updated, author="user")


async def _handle_artifact_pin(chat_id: str, frame: dict[str, Any]) -> None:
    artifact_id = frame.get("artifact_id", "")
    pinned = bool(frame.get("pinned"))
    from bark.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        row = await _artifact_for_chat(db, chat_id, artifact_id)
        if row is None:
            return
        updated = await set_pinned(db, artifact_id, pinned)
        if updated is not None:
            await _broadcast_artifact_updated(chat_id, updated, author="user")


async def _handle_artifact_delete(chat_id: str, frame: dict[str, Any]) -> None:
    artifact_id = frame.get("artifact_id", "")
    from bark.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        row = await _artifact_for_chat(db, chat_id, artifact_id)
        if row is None:
            return
        thread_id = row.thread_id
        ok = await delete_artifact(db, artifact_id)
        if ok:
            await manager.emit(
                chat_id,
                "artifact.deleted",
                artifact_id=artifact_id,
                thread_id=thread_id,
            )


def _coding_session_for_chat(chat_id: str, session_id: str):
    session = coding_manager.get(session_id)
    if session is None or session.chat_id != chat_id:
        return None
    return session


async def _handle_coding_input(chat_id: str, frame: dict[str, Any]) -> None:
    session_id = frame.get("session_id", "")
    data_b64 = frame.get("data", "")
    session = _coding_session_for_chat(chat_id, session_id)
    if session is None:
        return
    try:
        payload = base64.b64decode(data_b64, validate=True)
    except Exception:
        return
    if not payload:
        return
    try:
        await coding_manager.write(session_id, payload)
    except KeyError:
        return


async def _handle_coding_resize(chat_id: str, frame: dict[str, Any]) -> None:
    session_id = frame.get("session_id", "")
    if _coding_session_for_chat(chat_id, session_id) is None:
        return
    cols = int(frame.get("cols", 80))
    rows = int(frame.get("rows", 24))
    try:
        await coding_manager.resize(session_id, cols, rows)
    except KeyError:
        return


async def _handle_coding_stop(chat_id: str, frame: dict[str, Any]) -> None:
    session_id = frame.get("session_id", "")
    if _coding_session_for_chat(chat_id, session_id) is None:
        return
    await coding_manager.kill(session_id)


async def _handle_coding_attach(
    websocket: WebSocket,
    chat_id: str,
    frame: dict[str, Any],
) -> None:
    session_id = frame.get("session_id", "")
    session = _coding_session_for_chat(chat_id, session_id)
    if session is None:
        await _reconcile_missing_coding_session(websocket, chat_id, session_id)
        return
    scrollback = coding_manager.scrollback(session_id)
    if scrollback:
        await websocket.send_text(
            json.dumps(
                {
                    "type": "coding.output",
                    "session_id": session_id,
                    "data": base64.b64encode(scrollback).decode("ascii"),
                }
            )
        )
    if session.exit_code is not None:
        await websocket.send_text(
            json.dumps(
                {
                    "type": "coding.exit",
                    "session_id": session_id,
                    "code": session.exit_code,
                }
            )
        )


async def _handle_coding_restart(
    chat_id: str,
    frame: dict[str, Any],
    settings: Settings,
) -> None:
    artifact_id = frame.get("artifact_id", "")
    prompt = str(frame.get("prompt", ""))
    from bark.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        row = await _artifact_for_chat(db, chat_id, artifact_id)
        if row is None:
            await manager.emit(chat_id, "error", text="Terminal artifact not found.")
            return
        try:
            updated = await restart_terminal_artifact(
                chat_id, row, prompt=prompt, settings=settings, db=db
            )
        except RestartTerminalError as exc:
            await manager.emit(chat_id, "error", text=exc.message)
            return

    await _broadcast_artifact_updated(chat_id, updated, author="user")


def _workspace_relative_path(settings: Settings, path: str) -> str:
    resolved = Path(path).expanduser().resolve()
    try:
        return str(resolved.relative_to(settings.workspace_dir.resolve()))
    except ValueError:
        return path


def _build_user_text(raw_text: str, attachments: list[str], settings: Settings) -> str:
    user_text = raw_text.strip()
    if attachments:
        file_lines = "\n".join(
            f"[File saved at: {_workspace_relative_path(settings, path)}] "
            f"(use this exact path with send_file)"
            for path in attachments
        )
        if user_text:
            user_text = f"{user_text}\n{file_lines}"
        else:
            user_text = f"Process these attachments:\n{file_lines}"
    return user_text


async def _run_agent_turn(chat_id: str, frame: dict[str, Any], settings: Settings) -> None:
    raw_text = (frame.get("text") or "").strip()
    attachments = frame.get("attachments") or []
    if not raw_text and not attachments:
        return

    user_text = _build_user_text(raw_text, attachments, settings)
    thread_id = frame.get("thread_id", "")
    turn_id = frame.get("turn_id") or str(uuid.uuid4())
    edit_of = frame.get("edit_of") or None

    active = try_acquire_turn(chat_id, turn_id, thread_id)
    if active is None:
        await manager.emit(
            chat_id,
            "error",
            text="Turn in progress",
            turn_id=turn_id,
            thread_id=thread_id,
        )
        return

    cancelled = False
    active_thread_id = thread_id
    message_id = ""
    try:
        await manager.emit(
            chat_id,
            "turn.start",
            turn_id=turn_id,
            thread_id=thread_id,
        )

        on_status, on_text, on_rotation_suggest = make_ws_callbacks(
            chat_id,
            manager,
            turn_id=turn_id,
            thread_id=thread_id,
        )

        from bark.db.session import AsyncSessionLocal

        async with AsyncSessionLocal() as db:
            chat = await get_or_create_chat(db, chat_id)
            if thread_id:
                chat.thread_id = thread_id
                await db.commit()
                await db.refresh(chat)
            active_thread_id = chat.thread_id

            track = should_track_turn_tokens(settings)
            token_tracker = TurnTokenTracker() if track else None
            timer = TurnTimer() if settings.debug_timing else None
            llm_debug_tracker = TurnLlmDebugTracker() if should_track_llm_debug(settings) else None

            async def deliver_files(files: list[SendFile]) -> None:
                from sqlalchemy import select

                from bark.db.models import Message

                # Images render inline in the chat message (attachments →
                # markdown flow); no separate stage artifact is emitted.
                items = []
                for f in files:
                    url, mime = public_file_url(f.path, settings)
                    items.append({"url": url, "name": f.path.name, "mime": mime})
                if items:
                    result = await db.execute(
                        select(Message)
                        .where(
                            Message.chat_id == chat.id,
                            Message.thread_id == chat.thread_id,
                            Message.role == "assistant",
                        )
                        .order_by(Message.created_at.desc())
                        .limit(1)
                    )
                    last_assistant = result.scalar_one_or_none()
                    if last_assistant is not None:
                        await append_message_attachments(db, last_assistant, items)
                await manager.emit(
                    chat_id,
                    "files",
                    items=items,
                    turn_id=turn_id,
                    thread_id=active_thread_id,
                )

            async def deliver_artifacts(artifacts_list) -> None:
                for artifact in artifacts_list:
                    await _emit_stage_artifact(
                        db,
                        chat,
                        chat_id,
                        artifact,
                        turn_id=turn_id,
                        thread_id=active_thread_id,
                    )

            async def on_user_message_saved(message_id: str) -> None:
                await manager.emit(
                    chat_id,
                    "user.saved",
                    turn_id=turn_id,
                    thread_id=active_thread_id,
                    message_id=message_id,
                )

            await handle_agent_turn(
                db,
                settings,
                chat_id,
                "private",
                user_text,
                approval_manager,
                on_status=on_status,
                on_text=on_text,
                on_rotation_suggest=on_rotation_suggest,
                on_artifacts=deliver_artifacts,
                deliver_files=deliver_files,
                timer=timer,
                token_tracker=token_tracker,
                llm_debug_tracker=llm_debug_tracker,
                rotation_policy=settings.web_rotation_policy,  # type: ignore[arg-type]
                surface="web",
                cancel_event=active.cancel_event,
                edit_of_message_id=edit_of,
                on_user_message_saved=on_user_message_saved,
            )
            cancelled = active.cancel_event.is_set()

            from sqlalchemy import select

            from bark.db.models import Message

            result = await db.execute(
                select(Message)
                .where(Message.chat_id == chat.id, Message.role == "assistant")
                .order_by(Message.created_at.desc())
                .limit(1)
            )
            last_msg = result.scalar_one_or_none()
            llm_debug = None
            if last_msg:
                message_id = last_msg.id
                raw_debug = (last_msg.web_meta or {}).get("llm_debug")
                if isinstance(raw_debug, dict):
                    llm_debug = raw_debug

        await manager.emit(
            chat_id,
            "text.done",
            message_id=message_id,
            turn_id=turn_id,
            thread_id=active_thread_id,
            llm_debug=llm_debug,
        )
    finally:
        await manager.emit(
            chat_id,
            "turn.done",
            turn_id=turn_id,
            thread_id=active_thread_id,
            message_id=message_id,
            cancelled=cancelled,
        )
        release_turn(chat_id, turn_id)


app = create_app()
