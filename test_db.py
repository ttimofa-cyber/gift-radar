"""Интеграционные тесты БД (SQLite in-memory). Требуют: pip install -r requirements-dev.txt.
В среде разработки НЕ запускались (не было доступа к PyPI)."""
import os
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
import pytest, pytest_asyncio
from datetime import timedelta
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from giftradar.core import templates as T, filters as F
from giftradar.core.listing import ListingData
from giftradar.db import models as M, repo

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def s():
    eng = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with eng.begin() as c:
        await c.run_sync(M.Base.metadata.create_all)
    async with async_sessionmaker(eng, expire_on_commit=False)() as sess:
        yield sess


async def test_register_idempotent(s):
    _, c1 = await repo.ensure_user(s, 1, "a"); _, c2 = await repo.ensure_user(s, 1, "a")
    assert c1 and not c2


async def test_template_limit_default_delete(s):
    await repo.ensure_user(s, 1, "a")
    for i in range(12):
        await repo.add_template(s, 1, f"t{i}", "hi {gift}")
    with pytest.raises(T.TemplateError):
        await repo.add_template(s, 1, "t13", "x")
    first = (await repo.templates(s, 1))[0]
    assert await repo.set_default_template(s, 1, first.id)
    assert await repo.delete_template(s, 1, first.id)
    assert (await s.get(M.User, 1)).default_template_id is None
    assert await repo.add_template(s, 1, "new", "x")


async def test_other_user_cannot_delete(s):
    await repo.ensure_user(s, 1, "a"); await repo.ensure_user(s, 2, "b")
    t = await repo.add_template(s, 1, "t", "x")
    assert not await repo.delete_template(s, 2, t.id)


async def test_dedupe_and_favorites(s):
    await repo.ensure_user(s, 1, "a")
    l1, n1 = await repo.upsert_listing(s, ListingData("mock", "x1", gift_title="Pepe", price_ton=5))
    l2, n2 = await repo.upsert_listing(s, ListingData("mock", "x1", gift_title="Pepe", price_ton=4))
    assert n1 and not n2 and l1.id == l2.id and l2.price_ton == 4
    assert await repo.toggle_favorite(s, 1, l1.id) is True
    assert await repo.toggle_favorite(s, 1, l1.id) is False


async def test_filter_persist_and_notify_once(s):
    await repo.ensure_user(s, 1, "a")
    await repo.set_filter(s, 1, F.parse("max=10"))
    assert (await repo.get_filter(s, 1)).max_price == 10
    l, _ = await repo.upsert_listing(s, ListingData("mock", "x1", price_ton=5))
    assert await repo.enqueue(s, 1, l.id) is True
    assert await repo.enqueue(s, 1, l.id) is False


async def test_grant_and_expiry(s):
    await repo.ensure_user(s, 1, "a")
    sub = await repo.grant(s, 99, 1, 30)
    assert sub.expires_at > M.now() + timedelta(days=29)
    with pytest.raises(LookupError):
        await repo.grant(s, 99, 404, 5)


async def test_payment_activation_idempotent(s):
    await repo.ensure_user(s, 1, "a")
    s.add(M.Payment(user_id=1, plan="pro_30", amount_nano=5_000_000_000, memo="GR-1")); await s.commit()
    plans = {"pro_30": {"days": 30}}
    assert await repo.activate_verified_payment(s, 1, "hash1", plans) is True
    assert await repo.activate_verified_payment(s, 1, "hash1", plans) is False
    s.add(M.Payment(user_id=1, plan="pro_30", amount_nano=5_000_000_000, memo="GR-2")); await s.commit()
    assert await repo.activate_verified_payment(s, 2, "hash1", plans) is False  # тот же tx — отклонён


async def test_scanner_state_persist(s):
    s.add(M.ScannerState(key="last_ok", value={"at": "2026-01-01T00:00:00+00:00"})); await s.commit()
    assert (await s.get(M.ScannerState, "last_ok")).value["at"].startswith("2026")


# ---- платежи: полный путь с поддельным ответом TON API ----
from giftradar.config import Settings
from giftradar.core import payments as P
from giftradar.ton import service as ton

ADDR = P.to_friendly("0:" + "ab" * 32)


def cfg(**kw):
    base = dict(TON_PAYMENTS_ENABLED=True, TON_RECEIVE_ADDRESS=ADDR, DATABASE_URL="sqlite+aiosqlite://",
                PLANS_JSON='{"pro_30":{"title":"Pro","days":30,"price_ton":5}}')
    return Settings(**{**base, **kw})


async def test_payment_full_flow(s):
    c = cfg()
    await repo.ensure_user(s, 1, "a")
    p = await ton.create_payment(s, c, 1, "pro_30")
    now = int(M.now().timestamp())
    txs = [P.Tx("H1", ADDR, 5_000_000_000, p.memo, True, now + 5)]
    assert await ton.check_payment(s, c, p, []) == "pending"
    assert await ton.check_payment(s, c, p, txs) == "verified"
    sub = await s.get(M.Subscription, 1)
    first_exp = sub.expires_at
    assert await ton.check_payment(s, c, p, txs) == "verified"      # повтор не продлевает
    await s.refresh(sub)
    assert sub.expires_at == first_exp


async def test_payment_rejections(s):
    c = cfg()
    await repo.ensure_user(s, 1, "a")
    p = await ton.create_payment(s, c, 1, "pro_30")
    now = int(M.now().timestamp())
    for tx in (P.Tx("H1", ADDR, 1, p.memo, True, now), P.Tx("H2", ADDR, 5_000_000_000, "WRONG", True, now),
               P.Tx("H3", ADDR, 5_000_000_000, p.memo, False, now),
               P.Tx("H4", P.to_friendly("0:" + "cd" * 32), 5_000_000_000, p.memo, True, now)):
        assert await ton.check_payment(s, c, p, [tx]) == "pending"
    assert (await s.get(M.Subscription, 1)).expires_at is None


async def test_same_tx_cannot_pay_two_invoices(s):
    c = cfg()
    await repo.ensure_user(s, 1, "a")
    p1 = await ton.create_payment(s, c, 1, "pro_30")
    now = int(M.now().timestamp())
    assert await ton.check_payment(s, c, p1, [P.Tx("HX", ADDR, 5_000_000_000, p1.memo, True, now)]) == "verified"
    p2 = await ton.create_payment(s, c, 1, "pro_30")
    # злоумышленник подсовывает ту же транзакцию, но с чужим memo — не совпадёт по memo
    assert await ton.check_payment(s, c, p2, [P.Tx("HX", ADDR, 5_000_000_000, p1.memo, True, now)]) == "pending"


async def test_disabled_payments_never_confirm(s):
    c = cfg(TON_PAYMENTS_ENABLED=False)
    await repo.ensure_user(s, 1, "a")
    with pytest.raises(ton.PaymentsDisabled):
        await ton.create_payment(s, c, 1, "pro_30")


async def test_pending_limit(s):
    c = cfg()
    await repo.ensure_user(s, 1, "a")
    for _ in range(3):
        await ton.create_payment(s, c, 1, "pro_30")
    with pytest.raises(ValueError):
        await ton.create_payment(s, c, 1, "pro_30")
