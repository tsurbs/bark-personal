"""Reminder scheduling tools."""

from datetime import UTC, datetime

from pydantic_ai import RunContext
from sqlalchemy import select

from bark.agent.deps import AgentDeps
from bark.db.models import Reminder
from bark.memory.store import get_or_create_chat


async def schedule_reminder(
    ctx: RunContext[AgentDeps],
    message: str,
    fire_at_iso: str,
    recurrence: str | None = None,
) -> str:
    """Schedule a reminder. fire_at_iso must be ISO 8601 UTC (e.g. 2026-06-11T15:30:00)."""
    chat_id = ctx.deps.chat_id
    db = ctx.deps.db
    if chat_id is None or db is None:
        return "No chat context for reminder."

    chat = await get_or_create_chat(db, chat_id)

    try:
        fire_at = datetime.fromisoformat(fire_at_iso.replace("Z", "+00:00"))
        if fire_at.tzinfo:
            fire_at = fire_at.astimezone(UTC).replace(tzinfo=None)
    except ValueError:
        return f"Invalid datetime: {fire_at_iso}"

    reminder = Reminder(
        chat_id=chat.id,
        fire_at=fire_at,
        recurrence=recurrence,
        payload=message,
        status="pending",
    )
    ctx.deps.db.add(reminder)
    await ctx.deps.db.commit()
    await ctx.deps.db.refresh(reminder)

    from bark.scheduler import register_reminder_job

    await register_reminder_job(reminder.id, fire_at, recurrence)
    return f"Reminder scheduled for {fire_at_iso}: {message} (ID: {reminder.id[:8]})"


async def list_reminders(ctx: RunContext[AgentDeps]) -> str:
    """List pending reminders for this chat."""
    chat_id = ctx.deps.chat_id
    if chat_id is None:
        return "No chat context."
    chat = await get_or_create_chat(ctx.deps.db, chat_id)
    result = await ctx.deps.db.execute(
        select(Reminder)
        .where(Reminder.chat_id == chat.id, Reminder.status == "pending")
        .order_by(Reminder.fire_at.asc())
    )
    rows = list(result.scalars().all())
    if not rows:
        return "No pending reminders."
    lines = [
        f"- [{r.id[:8]}] {r.fire_at.isoformat()} — {r.payload}"
        + (f" (recurring: {r.recurrence})" if r.recurrence else "")
        for r in rows
    ]
    return "Pending reminders:\n" + "\n".join(lines)


async def cancel_reminder(ctx: RunContext[AgentDeps], reminder_id: str) -> str:
    """Cancel a reminder by ID prefix."""
    chat_id = ctx.deps.chat_id
    if chat_id is None:
        return "No chat context."
    chat = await get_or_create_chat(ctx.deps.db, chat_id)
    result = await ctx.deps.db.execute(
        select(Reminder).where(Reminder.chat_id == chat.id, Reminder.status == "pending")
    )
    matches = [r for r in result.scalars().all() if r.id.startswith(reminder_id)]
    if not matches:
        return f"No pending reminder matching '{reminder_id}'."

    from bark.scheduler import cancel_reminder_job

    for reminder in matches:
        reminder.status = "cancelled"
        await cancel_reminder_job(reminder.id)
    await ctx.deps.db.commit()
    return f"Cancelled {len(matches)} reminder(s)."
