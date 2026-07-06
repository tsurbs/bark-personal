"""PTY-backed opencode sessions keyed per web chat."""

from __future__ import annotations

import asyncio
import fcntl
import logging
import os
import pty
import struct
import subprocess
import termios
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from bark.coding.opencode import resolve_opencode_command
from bark.config import Settings, get_settings

logger = logging.getLogger(__name__)

OnOutput = Callable[[str, str, bytes], Awaitable[None]]
OnExit = Callable[[str, str, int], Awaitable[None]]
OnStarted = Callable[[str, str, str, str], Awaitable[None]]


@dataclass
class CodingSession:
    id: str
    chat_id: str
    project: str
    project_dir: Path
    master_fd: int
    process: subprocess.Popen[bytes]
    scrollback: bytearray = field(default_factory=bytearray)
    cols: int = 80
    rows: int = 24
    exit_code: int | None = None
    reader_task: asyncio.Task[None] | None = None
    idle_task: asyncio.Task[None] | None = None


class CodingSessionManager:
    """In-memory opencode PTY sessions — one live session per chat."""

    def __init__(self) -> None:
        self._sessions: dict[str, CodingSession] = {}
        self._chat_sessions: dict[str, str] = {}
        self._on_output: OnOutput | None = None
        self._on_exit: OnExit | None = None
        self._on_started: OnStarted | None = None

    def set_callbacks(
        self,
        *,
        on_output: OnOutput | None = None,
        on_exit: OnExit | None = None,
        on_started: OnStarted | None = None,
    ) -> None:
        self._on_output = on_output
        self._on_exit = on_exit
        self._on_started = on_started

    def get(self, session_id: str) -> CodingSession | None:
        return self._sessions.get(session_id)

    def session_for_chat(self, chat_id: str) -> CodingSession | None:
        session_id = self._chat_sessions.get(chat_id)
        if not session_id:
            return None
        return self._sessions.get(session_id)

    def live_session_ids(self) -> set[str]:
        return {
            sid
            for sid, sess in self._sessions.items()
            if sess.exit_code is None and sess.process.poll() is None
        }

    async def start(
        self,
        chat_id: str,
        project_dir: Path,
        project: str,
        prompt: str,
        *,
        settings: Settings | None = None,
    ) -> CodingSession:
        settings = settings or get_settings()
        await self._stop_chat_session(chat_id)

        session_id = str(uuid.uuid4())
        master_fd, slave_fd = pty.openpty()
        winsize = struct.pack("HHHH", 24, 80, 0, 0)
        fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, winsize)

        cmd = [resolve_opencode_command(settings)]
        if prompt.strip():
            cmd.extend(["--prompt", prompt.strip()])

        env = {**os.environ, "TERM": "xterm-256color"}
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=project_dir,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                env=env,
                start_new_session=True,
            )
        except OSError as exc:
            os.close(master_fd)
            os.close(slave_fd)
            raise RuntimeError(f"Failed to start opencode: {exc}") from exc
        os.close(slave_fd)

        session = CodingSession(
            id=session_id,
            chat_id=chat_id,
            project=project,
            project_dir=project_dir,
            master_fd=master_fd,
            process=proc,
        )
        self._sessions[session_id] = session
        self._chat_sessions[chat_id] = session_id
        session.reader_task = asyncio.create_task(self._reader_loop(session, settings))
        session.idle_task = asyncio.create_task(self._idle_watch(session, settings))
        if self._on_started:
            rel_path = str(project_dir)
            try:
                rel_path = str(project_dir.resolve().relative_to(settings.workspace_dir.resolve()))
            except ValueError:
                pass
            await self._on_started(chat_id, session_id, project, rel_path)
        return session

    async def write(self, session_id: str, data: bytes) -> None:
        session = self._require_live(session_id)
        os.write(session.master_fd, data)
        self._touch_idle(session, get_settings())

    async def resize(self, session_id: str, cols: int, rows: int) -> None:
        session = self._require_live(session_id)
        session.cols = max(cols, 1)
        session.rows = max(rows, 1)
        winsize = struct.pack("HHHH", session.rows, session.cols, 0, 0)
        fcntl.ioctl(session.master_fd, termios.TIOCSWINSZ, winsize)
        self._touch_idle(session, get_settings())

    async def kill(self, session_id: str) -> None:
        session = self._sessions.get(session_id)
        if session is None:
            return
        await self._terminate(session)

    def scrollback(self, session_id: str) -> bytes:
        session = self._sessions.get(session_id)
        if session is None:
            return b""
        return bytes(session.scrollback)

    def scrollback_since(self, session_id: str, offset: int) -> bytes:
        session = self._sessions.get(session_id)
        if session is None:
            return b""
        return bytes(session.scrollback[offset:])

    async def send_text(
        self,
        session_id: str,
        text: str,
        *,
        submit: bool = True,
        wait_seconds: float = 2.0,
        settings: Settings | None = None,
    ) -> bytes:
        """Write text to the PTY and return new output bytes after a short settle wait."""
        settings = settings or get_settings()
        session = self._require_live(session_id)
        offset = len(session.scrollback)
        payload = text.encode("utf-8")
        if submit:
            payload += b"\r"
        await self.write(session_id, payload)
        return await self._wait_for_output(session, offset, wait_seconds)

    async def _wait_for_output(
        self,
        session: CodingSession,
        offset: int,
        timeout: float,
    ) -> bytes:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        last_len = len(session.scrollback)
        stable_at = loop.time()
        while loop.time() < deadline:
            await asyncio.sleep(0.1)
            cur_len = len(session.scrollback)
            if cur_len > last_len:
                last_len = cur_len
                stable_at = loop.time()
            elif loop.time() - stable_at >= 0.35:
                break
        return bytes(session.scrollback[offset:])

    def _require_live(self, session_id: str) -> CodingSession:
        session = self._sessions.get(session_id)
        if session is None or session.exit_code is not None:
            raise KeyError(session_id)
        if session.process.poll() is not None:
            raise KeyError(session_id)
        return session

    def _append_scrollback(self, session: CodingSession, data: bytes, max_bytes: int) -> None:
        session.scrollback.extend(data)
        overflow = len(session.scrollback) - max_bytes
        if overflow > 0:
            del session.scrollback[:overflow]

    async def _reader_loop(self, session: CodingSession, settings: Settings) -> None:
        loop = asyncio.get_running_loop()
        fd = session.master_fd
        try:
            while True:
                try:
                    data = await loop.run_in_executor(None, os.read, fd, 4096)
                except OSError:
                    break
                if not data:
                    break
                self._append_scrollback(session, data, settings.coding_scrollback_bytes)
                if self._on_output:
                    await self._on_output(session.chat_id, session.id, data)
        finally:
            await self._finish_session(session)

    async def _finish_session(self, session: CodingSession) -> None:
        if session.exit_code is not None:
            return
        code = session.process.poll()
        if code is None:
            try:
                session.process.terminate()
                code = await asyncio.get_running_loop().run_in_executor(None, session.process.wait)
            except Exception:
                code = -1
        session.exit_code = code if code is not None else -1
        try:
            os.close(session.master_fd)
        except OSError:
            pass
        if session.idle_task and not session.idle_task.done():
            session.idle_task.cancel()
        if self._on_exit:
            await self._on_exit(session.chat_id, session.id, session.exit_code)

    async def _terminate(self, session: CodingSession) -> None:
        if session.reader_task and not session.reader_task.done():
            try:
                session.process.terminate()
            except Exception:
                pass
            try:
                await asyncio.wait_for(session.reader_task, timeout=3.0)
            except TimeoutError:
                session.process.kill()
                await session.reader_task
        else:
            await self._finish_session(session)
        self._sessions.pop(session.id, None)
        if self._chat_sessions.get(session.chat_id) == session.id:
            self._chat_sessions.pop(session.chat_id, None)

    async def _stop_chat_session(self, chat_id: str) -> None:
        existing = self.session_for_chat(chat_id)
        if existing is not None:
            await self._terminate(existing)

    def _touch_idle(self, session: CodingSession, settings: Settings) -> None:
        if session.idle_task and not session.idle_task.done():
            session.idle_task.cancel()
        session.idle_task = asyncio.create_task(self._idle_watch(session, settings))

    async def _idle_watch(self, session: CodingSession, settings: Settings) -> None:
        try:
            await asyncio.sleep(settings.coding_idle_minutes * 60)
            if session.exit_code is None and session.process.poll() is None:
                logger.info(
                    "Killing idle coding session %s (chat=%s)", session.id, session.chat_id
                )
                await self._terminate(session)
        except asyncio.CancelledError:
            pass


coding_manager = CodingSessionManager()
