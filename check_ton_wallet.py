"""Ручная проверка TON-интеграции ПЕРЕД включением платежей.
1) Задайте TON_RECEIVE_ADDRESS (и при необходимости TON_API_KEY) в окружении.
2) Отправьте на кошелёк тестовый перевод 0.01 TON с комментарием TEST1.
3) python scripts/check_ton_wallet.py TEST1  -> должно показать транзакцию: success=True, верные сумма и адрес."""
import asyncio, sys
from giftradar.config import get_settings
from giftradar.core.payments import Expected, verify
from giftradar.ton.client import fetch_recent


async def main(memo: str):
    cfg = get_settings()
    txs = await fetch_recent(cfg)
    print(f"Получено входящих транзакций: {len(txs)}")
    for t in txs:
        if t.comment.strip() == memo:
            v = verify(t, Expected(cfg.TON_RECEIVE_ADDRESS, 1, memo, 0), set())
            print(f"hash={t.hash} amount={t.amount_nano / 1e9} TON success={t.success} utime={t.utime} -> {v}")
            return
    print("Транзакция с таким комментарием не найдена (подождите 1–2 минуты или проверьте адрес/API).")


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "TEST1"))
