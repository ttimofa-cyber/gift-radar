# 🔷 Gift Radar

Telegram-бот: отслеживание новых объявлений о продаже NFT-подарков, фильтры, избранное, шаблоны сообщений продавцам, подписки (TON), админ-команды. Бот **никогда не пишет продавцам сам** — только готовит текст.

## Статус (честно)
См. `TEST_REPORT.md` и `KNOWN_LIMITATIONS.md`. Коротко: логика ядра проверена тестами; интеграции (aiogram, БД, Telethon, TON, Docker) написаны, но **не запускались** — в среде разработки не было интернета.

## Быстрый запуск на Railway
1. **Бот**: в Telegram откройте @BotFather → `/newbot` → сохраните токен (никому не отправляйте).
2. **API ID/Hash**: https://my.telegram.org → API development tools → создайте приложение.
3. **Сессия** (на своём компьютере): `pip install telethon`, `python generate_session.py` — введите данные в терминале. Лучше использовать отдельный аккаунт. Строку сессии вставляйте только в Railway Variables.
4. **Railway**: New Project → Deploy from GitHub (репозиторий с этим кодом; `.env` и сессии не коммитьте) → Add → Database → PostgreSQL.
5. **Variables** сервиса бота (см. `.env.example`): `BOT_TOKEN`, `DATABASE_URL=${{Postgres.DATABASE_URL}}`, `ADMIN_IDS`, `INTERNAL_API_KEY`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_SESSION_STRING`.
6. Deploy. При старте выполняется `alembic upgrade head`. Healthcheck: `/health`.
7. Сначала для проверки без Telegram-сессии: `SCANNER_SOURCE=mock`.

## Сервисы
Один сервис с `RUN_MODE=all` (бот + сканер + web) — обязателен. Можно разделить на три сервиса с `RUN_MODE=bot|scanner|web`; сканер защищён advisory-lock PostgreSQL, второй экземпляр простаивает.

## TON-платежи
Как это работает: бот создаёт счёт (сумма + уникальный комментарий `GR…`), пользователь переводит TON на `TON_RECEIVE_ADDRESS`, бот каждые `PAYMENT_POLL_SEC` секунд (и по кнопке «Проверить») запрашивает входящие транзакции (toncenter v3) и активирует подписку **только если**: транзакция успешна, адрес получателя совпадает (любой формат, с проверкой CRC), сумма не меньше счёта, комментарий точно равен memo, транзакция не старше счёта и её hash ещё не использован. Активация идемпотентна и защищена блокировкой строки и UNIQUE по `tx_hash`.

**Включение (по шагам):**
1. Задайте `TON_RECEIVE_ADDRESS` (ваш кошелёк) и желательно `TON_API_KEY` (toncenter).
2. Отправьте тестовый перевод 0.01 TON с комментарием `TEST1` и запустите `python scripts/check_ton_wallet.py TEST1` — должна появиться транзакция с `success=True` и `ok=True`/ожидаемым вердиктом.
3. Только после этого `TON_PAYMENTS_ENABLED=true`; сделайте реальную оплату минимального тарифа сами и проверьте, что подписка выдалась один раз.
До включения кнопки оплаты скрыты, подписка выдаётся только вручную: `/grant USER_ID DAYS`. Админ: `/payments` — последние счета.

## Тесты
`python -m unittest discover -s tests -p "test_core.py"` (ядро, без зависимостей) · `pip install -r requirements-dev.txt && pytest` (БД).

## Безопасность
Секреты только в Railway Variables; `.gitignore` исключает `.env`, `*.session`; логи маскируют токены; админ-команды проверяют `ADMIN_IDS`; `/internal/*` требует `X-API-Key`.


## Безопасный режим по умолчанию
`TON_PAYMENTS_ENABLED=false` по умолчанию. Не включайте оплату до проверки TON API на реальном кошельке по инструкции выше.
