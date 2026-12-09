"""Получение входящих транзакций кошелька через toncenter API v3.
Парсинг — чистая функция (тестируется на образце ответа). Сетевой вызов на реальной сети НЕ проверялся:
перед включением платежей запустите scripts/check_ton_wallet.py и проверьте вывод на тестовом переводе."""
from __future__ import annotations
from typing import TYPE_CHECKING
from giftradar.core.payments import Tx

if TYPE_CHECKING:
    from giftradar.config import Settings


def parse_transactions(data: dict) -> list[Tx]:
    out: list[Tx] = []
    for t in data.get("transactions", []) or []:
        m = t.get("in_msg") or {}
        if not m.get("source") or m.get("bounced"):          # внешние и возвратные сообщения — не оплата
            continue
        desc = t.get("description") or {}
        # успех только если явно aborted == False; нет данных -> считаем неуспешной
        success = ("aborted" in desc) and desc["aborted"] is False
        decoded = ((m.get("message_content") or {}).get("decoded")) or {}
        comment = decoded.get("comment") or ""
        try:
            amount = int(m.get("value") or 0)
        except (TypeError, ValueError):
            continue
        out.append(Tx(hash=str(t.get("hash", "")), destination=str(m.get("destination") or t.get("account") or ""),
                      amount_nano=amount, comment=str(comment), success=success, utime=int(t.get("now") or 0)))
    return out


async def fetch_recent(cfg: "Settings", limit: int = 100) -> list[Tx]:
    import httpx
    if not cfg.TON_RECEIVE_ADDRESS:
        raise RuntimeError("TON_RECEIVE_ADDRESS не задан")
    headers = {"X-API-Key": cfg.TON_API_KEY} if cfg.TON_API_KEY else {}
    async with httpx.AsyncClient(base_url=cfg.TON_API_BASE, headers=headers, timeout=15) as c:
        r = await c.get("/transactions", params={"account": cfg.TON_RECEIVE_ADDRESS, "limit": limit,
                                                  "sort": "desc", "direction": "in"})
        r.raise_for_status()
        return parse_transactions(r.json())
