"""Логика сроков подписки (чистая, время всегда UTC)."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def extend(current_expiry: datetime | None, days: int, now: datetime | None = None) -> datetime:
    if days <= 0 or days > 3650:
        raise ValueError("days must be 1..3650")
    now = now or utcnow()
    base = current_expiry if current_expiry and current_expiry > now else now
    return base + timedelta(days=days)


def is_active(expiry: datetime | None, now: datetime | None = None) -> bool:
    return bool(expiry and expiry > (now or utcnow()))


def expiring_soon(expiry: datetime | None, within_days: int = 3, now: datetime | None = None) -> bool:
    now = now or utcnow()
    return is_active(expiry, now) and expiry - now <= timedelta(days=within_days)
