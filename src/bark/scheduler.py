"""APScheduler for reminders and digests."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from croniter import croniter
from pydantic_ai.exceptions import UsageLimitExceeded
from sqlalchemy import select

from bark.agent.core import create_agent
from bark.agent.deps import AgentDeps
from bark.agent.limits import usage_limit_reply, usage_limits_for_settings
from bark.config import Settings
from bark.db.models import Reminder
from bark.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

MessageSender = Callable[[str, str], Awaitable[None]]

_scheduler: AsyncIOScheduler | None = None
_send_message: MessageSender | None = None
_settings: Settings | None = None


async def _fire_reminder(reminder_id: str) -> None:
    if _send_message is None or _settings is None:
        return
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Reminder).where(Reminder.id == reminder_id))
        reminder = result.scalar_one_or_none()
        if reminder is None or reminder.status != "pending":
            return

        await _send_message(reminder.chat_id, f"⏰ Reminder: {reminder.payload}")
        if reminder.recurrence:
            try:
                cron = croniter(reminder.recurrence, datetime.utcnow())
                next_fire = cron.get_next(datetime)
                reminder.fire_at = next_fire
                await db.commit()
                register_reminder_job_sync(reminder.id, next_fire, reminder.recurrence)
                return
            except Exception:
                logger.warning("Invalid recurrence for reminder %s", reminder_id, exc_info=True)

        reminder.status = "completed"
        await db.commit()


def register_reminder_job_sync(
    reminder_id: str,
    fire_at: datetime,
    recurrence: str | None = None,
) -> None:
    if _scheduler is None:
        return
    _scheduler.add_job(
        _fire_reminder,
        trigger="date",
        run_date=fire_at,
        args=[reminder_id],
        id=f"reminder-{reminder_id}",
        replace_existing=True,
    )


async def register_reminder_job(
    reminder_id: str,
    fire_at: datetime,
    recurrence: str | None = None,
) -> None:
    register_reminder_job_sync(reminder_id, fire_at, recurrence)


async def cancel_reminder_job(reminder_id: str) -> None:
    if _scheduler is None:
        return
    try:
        _scheduler.remove_job(f"reminder-{reminder_id}")
    except Exception:
        pass


async def load_pending_reminders() -> None:
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Reminder).where(Reminder.status == "pending").order_by(Reminder.fire_at.asc())
        )
        for reminder in result.scalars().all():
            if reminder.fire_at > datetime.utcnow():
                register_reminder_job_sync(reminder.id, reminder.fire_at, reminder.recurrence)


async def _owner_chat_id() -> str | None:
    if _settings is None:
        return None
    from bark.memory.store import get_or_create_chat, get_or_create_web_chat

    async with AsyncSessionLocal() as db:
        if _settings.web_enabled:
            chat = await get_or_create_web_chat(db)
            return chat.id
        if _settings.telegram_enabled and _settings.owner_telegram_id:
            chat = await get_or_create_chat(db, _settings.owner_telegram_id)
            return chat.id
    return None


async def _run_digest() -> None:
    if _send_message is None or _settings is None:
        return
    owner_chat_id = await _owner_chat_id()
    if owner_chat_id is None:
        return
    agent = create_agent(_settings)
    deps = AgentDeps(db=None, settings=_settings, chat_id=owner_chat_id)
    prompt = "Summarize today's calendar and any important unread email themes. Be brief."
    try:
        result = await agent.run(
            prompt,
            deps=deps,
            usage_limits=usage_limits_for_settings(_settings),
        )
        body = result.output
    except UsageLimitExceeded as exc:
        body = usage_limit_reply(exc, "")
    await _send_message(owner_chat_id, f"☀️ Morning digest\n\n{body}")


def start_scheduler(send_message: MessageSender, settings: Settings) -> AsyncIOScheduler:
    global _scheduler, _send_message, _settings
    _send_message = send_message
    _settings = settings
    scheduler = AsyncIOScheduler()
    _scheduler = scheduler

    if settings.digest_cron:
        scheduler.add_job(_run_digest, trigger="cron", ** _parse_cron(settings.digest_cron))

    scheduler.start()
    return scheduler


def _parse_cron(cron_expr: str) -> dict:
    parts = cron_expr.split()
    if len(parts) == 5:
        return {
            "minute": parts[0],
            "hour": parts[1],
            "day": parts[2],
            "month": parts[3],
            "day_of_week": parts[4],
        }
    return {"hour": "8", "minute": "0"}
