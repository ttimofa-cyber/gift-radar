"""Операции с БД. Каждая функция — одна транзакция (commit внутри)."""
from __future__ import annotations
from datetime import timedelta
from sqlalchemy import func, select, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from giftradar.core import filters as F, templates as T, subscriptions as S
from giftradar.core.listing import ListingData
from giftradar.db import models as M


async def ensure_user(s: AsyncSession, uid: int, username: str | None) -> tuple[M.User, bool]:
    u = await s.get(M.User, uid)
    created = False
    if u is None:
        u = M.User(id=uid, username=username)
        s.add(u)
        try:
            await s.flush()
            s.add_all([M.NotificationSettings(user_id=uid), M.Subscription(user_id=uid),
                       M.UserFilter(user_id=uid, data={})])
            await s.commit()
            created = True
        except IntegrityError:        # гонка: параллельный /start
            await s.rollback()
            u = await s.get(M.User, uid)
    elif username != u.username:
        u.username = username
        await s.commit()
    return u, created


async def get_filter(s, uid) -> F.Filter:
    row = await s.get(M.UserFilter, uid)
    return F.Filter(**(row.data or {})) if row else F.Filter()


async def set_filter(s, uid, f: F.Filter) -> None:
    from dataclasses import asdict
    row = await s.get(M.UserFilter, uid)
    if row is None:
        s.add(M.UserFilter(user_id=uid, data=asdict(f)))
    else:
        row.data = asdict(f)
    await s.commit()


# ---------- listings ----------
async def upsert_listing(s: AsyncSession, d: ListingData) -> tuple[M.Listing, bool]:
    q = select(M.Listing).where(M.Listing.source == d.source, M.Listing.external_id == d.external_id)
    row = (await s.execute(q)).scalar_one_or_none()
    if row:
        row.last_seen = M.now()
        row.price_ton, row.price_stars = d.price_ton, d.price_stars
        await s.commit()
        return row, False
    row = M.Listing(source=d.source, external_id=d.external_id, gift_title=d.gift_title, model=d.model,
                    number=d.number, price_ton=d.price_ton, price_stars=d.price_stars,
                    seller_id=d.seller_id, seller_username=d.seller_username, url=d.url, extra=d.extra)
    s.add(row)
    try:
        await s.commit()
        return row, True
    except IntegrityError:
        await s.rollback()
        row = (await s.execute(q)).scalar_one()
        return row, False


def listing_dict(l: M.Listing) -> dict:
    return {"gift_title": l.gift_title, "model": l.model, "number": l.number,
            "price_ton": l.price_ton, "seller_username": l.seller_username}


async def list_listings(s, f: F.Filter | None, sort: str, page: int, size: int = 5):
    q = select(M.Listing)
    if f:
        if f.name: q = q.where(M.Listing.gift_title.ilike(f"%{f.name}%"))
        if f.model: q = q.where(M.Listing.model.ilike(f"%{f.model}%"))
        if f.seller: q = q.where(func.lower(M.Listing.seller_username) == f.seller)
        if f.min_price is not None: q = q.where(M.Listing.price_ton >= f.min_price)
        if f.max_price is not None: q = q.where(M.Listing.price_ton <= f.max_price)
        if f.min_number is not None: q = q.where(M.Listing.number >= f.min_number)
        if f.max_number is not None: q = q.where(M.Listing.number <= f.max_number)
    order = {"price": M.Listing.price_ton.asc().nulls_last(), "date": M.Listing.first_seen.desc()}[sort]
    total = (await s.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (await s.execute(q.order_by(order, M.Listing.id.desc()).offset(page * size).limit(size))).scalars().all()
    return rows, total


# ---------- favorites ----------
async def toggle_favorite(s, uid: int, lid: int) -> bool:
    row = (await s.execute(select(M.Favorite).where(M.Favorite.user_id == uid, M.Favorite.listing_id == lid))).scalar_one_or_none()
    if row:
        await s.delete(row); await s.commit(); return False
    s.add(M.Favorite(user_id=uid, listing_id=lid))
    try:
        await s.commit()
    except IntegrityError:
        await s.rollback()
    return True


async def favorites(s, uid, page, size=5):
    q = select(M.Listing).join(M.Favorite, M.Favorite.listing_id == M.Listing.id).where(M.Favorite.user_id == uid)
    total = (await s.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (await s.execute(q.order_by(M.Favorite.created_at.desc()).offset(page * size).limit(size))).scalars().all()
    return rows, total


async def count(s, model, *where) -> int:
    return (await s.execute(select(func.count()).select_from(model).where(*where))).scalar_one()


# ---------- templates ----------
async def add_template(s, uid, name, text) -> M.Template:
    name, text = T.validate(name, text)
    n = await count(s, M.Template, M.Template.user_id == uid)
    if not T.can_add(n):
        raise T.TemplateError(f"Максимум {T.MAX_TEMPLATES} шаблонов")
    t = M.Template(user_id=uid, name=name, text=text)
    s.add(t)
    try:
        await s.commit()
    except IntegrityError:
        await s.rollback()
        raise T.TemplateError("Шаблон с таким названием уже есть")
    return t


async def edit_template(s, uid, tid, name=None, text=None):
    t = await s.get(M.Template, tid)
    if not t or t.user_id != uid:
        raise T.TemplateError("Шаблон не найден")
    n, x = T.validate(name or t.name, text or t.text)
    t.name, t.text = n, x
    try:
        await s.commit()
    except IntegrityError:
        await s.rollback(); raise T.TemplateError("Шаблон с таким названием уже есть")


async def delete_template(s, uid, tid) -> bool:
    t = await s.get(M.Template, tid)
    if not t or t.user_id != uid:
        return False
    u = await s.get(M.User, uid)
    if u.default_template_id == tid:
        u.default_template_id = None
    await s.delete(t); await s.commit()
    return True


async def set_default_template(s, uid, tid) -> bool:
    t = await s.get(M.Template, tid)
    if not t or t.user_id != uid:
        return False
    (await s.get(M.User, uid)).default_template_id = tid
    await s.commit()
    return True


async def templates(s, uid):
    return (await s.execute(select(M.Template).where(M.Template.user_id == uid).order_by(M.Template.id))).scalars().all()


# ---------- subscriptions / payments ----------
async def grant(s, admin_id: int, uid: int, days: int, plan: str = "pro") -> M.Subscription:
    sub = await s.get(M.Subscription, uid)
    if sub is None:
        raise LookupError("user not found")
    sub.expires_at = S.extend(sub.expires_at, days)
    sub.plan, sub.expiry_notified = plan, False
    s.add(M.AdminLog(admin_id=admin_id, action="grant", details=f"user={uid} days={days}"))
    await s.commit()
    return sub


async def activate_verified_payment(s, pay_id: int, tx_hash: str, plans: dict) -> bool:
    """Единственное место активации оплаты. Идемпотентно: повторный вызов вернёт False."""
    p = await s.get(M.Payment, pay_id, with_for_update=True)
    if p is None or p.status in ("verified", "rejected"):
        return False
    dup = (await s.execute(select(M.Payment.id).where(M.Payment.tx_hash == tx_hash))).first()
    if dup:
        p.status, p.verdict = "rejected", "transaction_already_used"
        await s.commit(); return False
    sub = await s.get(M.Subscription, p.user_id)
    sub.expires_at = S.extend(sub.expires_at, plans[p.plan]["days"])
    sub.plan, sub.expiry_notified = p.plan, False
    p.status, p.tx_hash, p.verdict, p.verified_at = "verified", tx_hash, "verified", M.now()
    await s.commit()
    return True


# ---------- notifications ----------
async def enqueue(s, uid: int, lid: int) -> bool:
    s.add(M.NotificationQueue(user_id=uid, listing_id=lid))
    try:
        await s.commit(); return True
    except IntegrityError:
        await s.rollback(); return False


async def notify_candidates(s):
    """Пользователи с включёнными уведомлениями + их фильтры."""
    q = (select(M.User.id, M.UserFilter.data)
         .join(M.NotificationSettings, M.NotificationSettings.user_id == M.User.id)
         .join(M.UserFilter, M.UserFilter.user_id == M.User.id)
         .where(M.NotificationSettings.enabled.is_(True), M.User.is_banned.is_(False)))
    return (await s.execute(q)).all()


async def sent_today(s, uid) -> int:
    since = M.now() - timedelta(days=1)
    return await count(s, M.NotificationQueue, M.NotificationQueue.user_id == uid,
                       M.NotificationQueue.status == "sent", M.NotificationQueue.sent_at >= since)
