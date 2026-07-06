"""CLI session context mirroring the Telegram middleware stack."""

from __future__ import annotations

from dataclasses import dataclass, field

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from rich.console import Console
from rich.panel import Panel

from bark.cli.approval import CliApprovalManager
from bark.cli.output import (
    CliStreamRenderer,
    deliver_files,
    render_llm_debug,
    render_timing,
    render_tokens,
)
from bark.config import Settings
from bark.conversation.llm_debug import TurnLlmDebugTracker, should_track_llm_debug
from bark.conversation.timing import TurnTimer
from bark.conversation.tokens import TurnTokenTracker, should_track_turn_tokens
from bark.conversation.turn import handle_agent_turn
from bark.db.session import AsyncSessionLocal
from bark.mcp import load_mcp_toolsets_from_settings
from bark.scheduler import load_pending_reminders, start_scheduler


@dataclass
class CliSession:
    settings: Settings
    console: Console
    chat_id: int
    chat_kind: str = "private"
    auto_approve: bool = False
    scheduler: AsyncIOScheduler | None = None
    approval_manager: CliApprovalManager = field(init=False)

    def __post_init__(self) -> None:
        self.approval_manager = CliApprovalManager(self.console, auto_approve=self.auto_approve)

    async def startup(self, *, with_scheduler: bool = True) -> None:
        load_mcp_toolsets_from_settings(self.settings)
        if not with_scheduler:
            return

        async def notify(chat_db_id: str, text: str) -> None:
            from bark.memory.store import get_or_create_chat

            async with AsyncSessionLocal() as db:
                chat = await get_or_create_chat(db, self.chat_id)
            if chat_db_id == chat.id:
                self.console.print()
                self.console.print(Panel(text, title="[bold yellow]Notification[/bold yellow]"))

        self.scheduler = start_scheduler(notify, self.settings)
        await load_pending_reminders()

    async def shutdown(self) -> None:
        if self.scheduler is not None:
            self.scheduler.shutdown(wait=False)
            self.scheduler = None

    async def run_turn(self, user_text: str) -> str:
        track = should_track_turn_tokens(self.settings)
        debug = self.settings.debug_timing
        timer = TurnTimer() if debug else None
        token_tracker = TurnTokenTracker() if track else None
        llm_debug_tracker = TurnLlmDebugTracker() if should_track_llm_debug(self.settings) else None
        renderer = CliStreamRenderer(self.console)
        renderer.start()
        try:
            async with AsyncSessionLocal() as db:
                final_text, files, _rotation = await handle_agent_turn(
                    db,
                    self.settings,
                    self.chat_id,
                    self.chat_kind,
                    user_text,
                    self.approval_manager,
                    on_status=renderer.on_status,
                    on_text=renderer.on_text,
                    deliver_files=None,
                    timer=timer,
                    token_tracker=token_tracker,
                    llm_debug_tracker=llm_debug_tracker,
                    surface="cli",
                )
        finally:
            renderer.stop()

        if debug:
            if timer is not None:
                with timer.step("render reply"):
                    renderer.finish(final_text)
                    deliver_files(self.console, files)
                timer.finish()
                render_timing(self.console, timer)
            else:
                renderer.finish(final_text)
                deliver_files(self.console, files)
            if token_tracker is not None:
                render_tokens(self.console, token_tracker)
            if llm_debug_tracker is not None and llm_debug_tracker.has_data():
                render_llm_debug(self.console, llm_debug_tracker)
        else:
            renderer.finish(final_text)
            deliver_files(self.console, files)
        return final_text
