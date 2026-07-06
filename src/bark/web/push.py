"""Web Push (VAPID + pywebpush) and subscription storage."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from bark.config import Settings, get_settings
from bark.db.models import PushSubscription
from bark.db.session import AsyncSessionLocal
from bark.web.ws import manager

logger = logging.getLogger(__name__)


async def save_push_subscription(
    db: AsyncSession,
    chat_id: str,
    subscription: dict,
) -> PushSubscription:
    endpoint = subscription.get("endpoint", "")
    if not endpoint:
        raise ValueError("Subscription missing endpoint")

    existing = await db.execute(
        select(PushSubscription).where(PushSubscription.endpoint == endpoint)
    )
    row = existing.scalar_one_or_none()
    if row is not None:
        row.chat_id = chat_id
        row.subscription_json = subscription
        await db.commit()
        await db.refresh(row)
        return row

    sub = PushSubscription(
        id=str(uuid.uuid4()),
        chat_id=chat_id,
        endpoint=endpoint,
        subscription_json=subscription,
    )
    db.add(sub)
    await db.commit()
    await db.refresh(sub)
    return sub


async def delete_push_subscription(db: AsyncSession, chat_id: str, endpoint: str) -> bool:
    result = await db.execute(
        delete(PushSubscription).where(
            PushSubscription.chat_id == chat_id,
            PushSubscription.endpoint == endpoint,
        )
    )
    await db.commit()
    return (result.rowcount or 0) > 0


async def send_web_push(chat_id: str, payload: dict) -> None:
    """Send push to all subscriptions for a chat. No-op if VAPID not configured."""
    settings = get_settings()
    if not settings.web_push_vapid_private_key or not settings.web_push_vapid_public_key:
        return

    from pywebpush import WebPushException, webpush

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(PushSubscription).where(PushSubscription.chat_id == chat_id)
        )
        subs = list(result.scalars().all())

    if not subs:
        return

    data = json.dumps(payload)
    for sub in subs:
        try:
            await asyncio.to_thread(
                webpush,
                subscription_info=sub.subscription_json,
                data=data,
                vapid_private_key=settings.web_push_vapid_private_key,
                vapid_claims={"sub": settings.web_push_vapid_claims_email},
                timeout=10,
            )
        except WebPushException as exc:
            logger.warning("Web push failed for %s: %s", sub.endpoint[:40], exc)
        except Exception:
            logger.debug("Web push error", exc_info=True)


async def multi_surface_notify(chat_db_id: str, text: str, settings: Settings) -> None:
    """Notify owner: Web Push → WebSocket → optional Telegram fallback."""
    payload = {"type": "reminder", "text": text}

    await send_web_push(chat_db_id, payload)

    if manager.is_connected(chat_db_id):
        await manager.broadcast_reminder(chat_db_id, text)
        return

    if not settings.telegram_enabled or not settings.telegram_bot_token:
        return

    from sqlalchemy import select

    from bark.db.models import Chat
    from bark.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Chat).where(Chat.id == chat_db_id))
        chat = result.scalar_one_or_none()
        if chat is None or chat.telegram_chat_id is None:
            return
        telegram_chat_id = chat.telegram_chat_id

    from aiogram import Bot
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode

    bot = Bot(
        token=settings.telegram_bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    try:
        await bot.send_message(telegram_chat_id, text)
    finally:
        await bot.session.close()
