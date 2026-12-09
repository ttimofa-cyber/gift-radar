"""Рассылка из notification_queue: лимиты, повторы, обработка блокировок бота."""
from __future__ import annotations
import asyncio, logging
from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter, TelegramForbiddenError, TelegramAPIError
from sqlalchemy import select
from giftradar.config import Settings
from giftradar.core import subscriptions as S
from giftradar.core.ratelimit import SlidingLimiter
from giftradar.db import models as M, repo
from giftradar.db.session import session
from giftradar.bot import views as V

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


async def deliver_batch(bot: Bot, cfg: Settings, limiter: SlidingLimiter, batch: int = 30) -> int:
    sent = 0
    async with session() as s:
        rows = (await s.execute(select(M.NotificationQueue).where(M.NotificationQueue.status == "pending")
                                .order_by(M.NotificationQueue.id).limit(batch))).scalars().all()
        for q in rows:
            sub = await s.get(M.Subscription, q.user_id)
            if not S.is_active(sub.expires_at if sub else None):
                if await repo.sent_today(s, q.user_id) >= cfg.FREE_DAILY_NOTIFICATIONS:
                    continue            # дневной лимит free: остаётся в очереди до завтра
            if not limiter.allow(q.user_id):
                continue
            l = await s.get(M.Listing, q.listing_id)
            try:
                await bot.send_message(q.user_id, "🔔 <b>Новое объявление</b>\n\n" + V.card_text(l),
                                       parse_mode="HTML", reply_markup=V.card_kb(l, False))
                q.status, q.sent_at, sent = "sent", M.now(), sent + 1
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after); break
            except TelegramForbiddenError:      # пользователь заблокировал бота
                q.status = "failed"
                ns = await s.get(M.NotificationSettings, q.user_id)
                if ns: ns.enabled = False
            except TelegramAPIError:
                q.attempts += 1
                if q.attempts >= MAX_ATTEMPTS: q.status = "failed"
            await s.commit()
            await asyncio.sleep(0.05)
        await s.commit()
    return sent


async def expiry_warnings(bot: Bot) -> None:
    async with session() as s:
        subs = (await s.execute(select(M.Subscription).where(M.Subscription.expires_at.is_not(None)))).scalars().all()
        for sub in subs:
            if not sub.expiry_notified and S.expiring_soon(sub.expires_at, 3):
                try:
                    await bot.send_message(sub.user_id, f"⏳ Подписка заканчивается {sub.expires_at:%d.%m.%Y}. Продлить: /start → 💎 Подписка")
                except TelegramAPIError:
                    pass
                sub.expiry_notified = True
        await s.commit()


async def run_forever(bot: Bot, cfg: Settings, stop: asyncio.Event):
    limiter = SlidingLimiter(cfg.NOTIFY_PER_MINUTE, 60)
    tick = 0
    while not stop.is_set():
        try:
            await deliver_batch(bot, cfg, limiter)
            tick += 1
            if tick % 120 == 0:
                await expiry_warnings(bot)
        except Exception:
            log.exception("notifier error")
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except asyncio.TimeoutError:
            pass


async def payments_loop(bot: Bot, cfg: Settings, stop: asyncio.Event):
    """Раз в PAYMENT_POLL_SEC сверяет неоплаченные счета с блокчейном (только если оплата включена)."""
    from giftradar.ton import service as ton
    from giftradar.ton.client import fetch_recent
    while not stop.is_set():
        if ton.ready(cfg):
            try:
                async with session() as s:
                    for p in await ton.reconcile(s, cfg, fetch_recent):
                        sub = await s.get(M.Subscription, p.user_id)
                        try:
                            await bot.send_message(p.user_id, f"✅ Оплата получена. Подписка активна до {sub.expires_at:%d.%m.%Y}.")
                        except TelegramAPIError:
                            pass
            except Exception:
                log.exception("payments loop error")
        try:
            await asyncio.wait_for(stop.wait(), timeout=cfg.PAYMENT_POLL_SEC)
        except asyncio.TimeoutError:
            pass
