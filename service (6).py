"""Создание и проверка платежей. Единственный путь активации подписки за деньги."""
from __future__ import annotations
import logging, secrets
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from giftradar.config import Settings
from giftradar.core.payments import Expected, Tx, ton_to_nano, verify
from giftradar.db import models as M, repo

log = logging.getLogger(__name__)
MAX_PENDING_PER_USER = 3


class PaymentsDisabled(RuntimeError):
    pass


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def ready(cfg: Settings) -> bool:
    return bool(cfg.TON_PAYMENTS_ENABLED and cfg.TON_RECEIVE_ADDRESS)


async def create_payment(s, cfg: Settings, uid: int, plan: str) -> M.Payment:
    if not ready(cfg):
        raise PaymentsDisabled("Оплата TON отключена")
    if plan not in cfg.plans:
        raise ValueError("Неизвестный тариф")
    pending = (await s.execute(select(M.Payment).where(M.Payment.user_id == uid, M.Payment.status == "pending"))).scalars().all()
    live = [p for p in pending if _utc(p.created_at) + timedelta(minutes=cfg.PAYMENT_TTL_MIN) > M.now()]
    if len(live) >= MAX_PENDING_PER_USER:
        raise ValueError("Слишком много неоплаченных счетов. Дождитесь их истечения.")
    p = M.Payment(user_id=uid, plan=plan, amount_nano=ton_to_nano(cfg.plans[plan]["price_ton"]),
                  memo="GR" + secrets.token_hex(6).upper())
    s.add(p)
    await s.commit()
    return p


async def check_payment(s, cfg: Settings, p: M.Payment, txs: list[Tx]) -> str:
    """Возвращает итог: verified | pending | expired | rejected. Подписка активируется только внутри."""
    if p.status == "verified":
        return "verified"
    if p.status in ("rejected",):
        return "rejected"
    if not ready(cfg):
        return "pending"            # платежи выключены — ничего не подтверждаем
    created = _utc(p.created_at)
    mine = [t for t in txs if t.comment.strip() == p.memo]
    used = {h for (h,) in (await s.execute(select(M.Payment.tx_hash).where(M.Payment.tx_hash.is_not(None)))).all()}
    exp = Expected(cfg.TON_RECEIVE_ADDRESS, p.amount_nano, p.memo, int(created.timestamp()) - 60)
    first_reason = "transaction_not_found"
    for i, tx in enumerate(mine):
        v = verify(tx, exp, used)
        if i == 0:
            first_reason = v.reason
        if v.ok:
            if await repo.activate_verified_payment(s, p.id, tx.hash, cfg.plans):
                log.info("payment %s verified tx=%s", p.id, tx.hash)
            await s.refresh(p)
            return p.status
    p.verdict = first_reason
    if not mine and created + timedelta(minutes=cfg.PAYMENT_TTL_MIN) < M.now():
        p.status = "expired"
    await s.commit()
    return p.status


async def reconcile(s, cfg: Settings, fetch) -> list[M.Payment]:
    """Фоновая сверка всех неоплаченных счетов одним запросом к TON API. Возвращает подтверждённые."""
    # pending + недавно истёкшие: поздний перевод тоже должен активироваться автоматически
    since = M.now() - timedelta(hours=24)
    pend = (await s.execute(select(M.Payment).where(
        M.Payment.status.in_(("pending", "expired")), M.Payment.created_at >= since))).scalars().all()
    if not pend:
        return []
    txs = await fetch(cfg)
    done = []
    for p in pend:
        was = p.status
        if await check_payment(s, cfg, p, txs) == "verified" and was != "verified":
            done.append(p)
    return done
