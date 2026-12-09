"""Адаптеры источников объявлений. Новый источник = новый класс с методом fetch()."""
from __future__ import annotations
import asyncio, logging
from typing import Protocol
from giftradar.config import Settings
from giftradar.core.listing import ListingData

log = logging.getLogger(__name__)


class Source(Protocol):
    name: str
    async def fetch(self) -> list[ListingData]: ...
    async def close(self) -> None: ...


class MockSource:
    """Тестовый источник. НЕ реальные данные: только для проверки конвейера."""
    name = "mock"

    def __init__(self, items: list[ListingData] | None = None):
        self.items = items or []

    async def fetch(self):
        return list(self.items)

    async def close(self): ...


class TelegramGiftsSource:
    """MTProto (Telethon): payments.getStarGifts + payments.getResaleStarGifts.

    ВНИМАНИЕ: не проверено на реальном API (в среде разработки не было сети и сессии).
    Имена полей соответствуют схеме Telegram, но их нужно подтвердить при первом запуске
    (см. docs/KNOWN_LIMITATIONS.md). Поля, которых нет в ответе, остаются None.
    """
    name = "telegram"

    def __init__(self, cfg: Settings):
        self.cfg = cfg
        self.client = None
        self._last_call = 0.0

    async def _connect(self):
        if self.client:
            return
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        c = self.cfg
        if not (c.TELEGRAM_API_ID and c.TELEGRAM_API_HASH and c.TELEGRAM_SESSION_STRING):
            raise RuntimeError("Не заданы TELEGRAM_API_ID / TELEGRAM_API_HASH / TELEGRAM_SESSION_STRING")
        self.client = TelegramClient(StringSession(c.TELEGRAM_SESSION_STRING), c.TELEGRAM_API_ID, c.TELEGRAM_API_HASH)
        await self.client.connect()
        if not await self.client.is_user_authorized():
            raise RuntimeError("Сессия недействительна — сгенерируйте новую (scripts/generate_session.py)")

    async def _call(self, req, retries: int = 4):
        from telethon.errors import FloodWaitError
        for attempt in range(retries):
            gap = self.cfg.SCAN_MIN_REQUEST_GAP_SEC - (asyncio.get_running_loop().time() - self._last_call)
            if gap > 0:
                await asyncio.sleep(gap)
            try:
                res = await self.client(req)
                self._last_call = asyncio.get_running_loop().time()
                return res
            except FloodWaitError as e:
                wait = e.seconds + 1
                log.warning("FloodWait %ss", wait)
                await asyncio.sleep(wait)
            except (ConnectionError, asyncio.TimeoutError, OSError):
                await asyncio.sleep(2 ** attempt)
        raise RuntimeError("Telegram API недоступен после повторных попыток")

    async def fetch(self) -> list[ListingData]:
        from telethon.tl.functions.payments import GetStarGiftsRequest, GetResaleStarGiftsRequest
        await self._connect()
        out: list[ListingData] = []
        gifts = await self._call(GetStarGiftsRequest(hash=0))
        for g in getattr(gifts, "gifts", []) or []:
            # только подарки, у которых есть перепродажа
            if not getattr(g, "availability_resale", 0):
                continue
            offset = ""
            for _ in range(self.cfg.SCAN_MAX_PAGES_PER_GIFT):
                res = await self._call(GetResaleStarGiftsRequest(
                    gift_id=g.id, offset=offset, limit=self.cfg.SCAN_PAGE_LIMIT, sort_by_price=False))
                users = {u.id: u for u in getattr(res, "users", []) or []}
                for item in getattr(res, "gifts", []) or []:
                    out.append(self._to_listing(item, users))
                offset = getattr(res, "next_offset", None)
                if not offset:
                    break
        return out

    @staticmethod
    def _to_listing(item, users) -> ListingData:
        price_ton = price_stars = None
        for a in getattr(item, "resell_amount", None) or []:
            kind = type(a).__name__
            if kind == "StarsTonAmount":
                price_ton = a.amount / 1e9
            elif kind == "StarsAmount":
                price_stars = a.amount
        owner = getattr(item, "owner_id", None)
        uid = getattr(owner, "user_id", None)
        user = users.get(uid) if uid else None
        slug = getattr(item, "slug", None)
        model = next((a.name for a in getattr(item, "attributes", []) or [] if type(a).__name__ == "StarGiftAttributeModel"), None)
        return ListingData(
            source="telegram", external_id=str(getattr(item, "id", None) or slug),
            gift_title=getattr(item, "title", None), model=model, number=getattr(item, "num", None),
            price_ton=price_ton, price_stars=price_stars, seller_id=uid,
            seller_username=getattr(user, "username", None) if user else None,
            url=f"https://t.me/nft/{slug}" if slug else None)

    async def close(self):
        if self.client:
            await self.client.disconnect()


def make_source(cfg: Settings) -> Source:
    return MockSource() if cfg.SCANNER_SOURCE == "mock" else TelegramGiftsSource(cfg)
