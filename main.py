"""Точка входа. RUN_MODE: all | bot | scanner | web."""
from __future__ import annotations
import asyncio, logging, signal
import uvicorn
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from giftradar import logging_setup
from giftradar.config import get_settings
from giftradar.db.models import Base
from giftradar.db.session import engine

log = logging.getLogger("giftradar")


async def init_db_if_sqlite():
    """Только для локального SQLite. В PostgreSQL схему создаёт Alembic (alembic upgrade head)."""
    eng = engine()
    if eng.dialect.name == "sqlite":
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)


async def main():
    cfg = get_settings()
    logging_setup.setup(cfg.LOG_LEVEL)
    await init_db_if_sqlite()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass

    mode, tasks = cfg.RUN_MODE, []
    bot = Bot(cfg.BOT_TOKEN) if cfg.BOT_TOKEN and mode in ("all", "bot", "scanner") else None

    async def alert_admins(msg: str):
        if bot:
            for a in cfg.admin_ids:
                try: await bot.send_message(a, f"⚠️ {msg[:500]}")
                except Exception: pass

    if mode in ("all", "web"):
        from giftradar.web.app import app
        server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=cfg.PORT, log_level="warning"))
        server.install_signal_handlers = lambda: None
        tasks.append(asyncio.create_task(server.serve()))
        tasks.append(asyncio.create_task(_stop_server(server, stop)))
    if mode in ("all", "bot"):
        from giftradar.bot.handlers import router
        from giftradar.bot import notifier
        dp = Dispatcher(storage=MemoryStorage()); dp.include_router(router)
        tasks.append(asyncio.create_task(dp.start_polling(bot, handle_signals=False)))
        tasks.append(asyncio.create_task(notifier.run_forever(bot, cfg, stop)))
        tasks.append(asyncio.create_task(notifier.payments_loop(bot, cfg, stop)))
        tasks.append(asyncio.create_task(_stop_dp(dp, stop)))
    if mode in ("all", "scanner"):
        from giftradar.scanner import service
        from giftradar.scanner.sources import make_source
        tasks.append(asyncio.create_task(service.run_forever(cfg, make_source(cfg), stop, alert_admins)))

    if not tasks:
        raise SystemExit(f"Неизвестный RUN_MODE={mode}")
    await stop.wait()
    log.info("Остановка...")
    await asyncio.wait(tasks, timeout=20)
    if bot:
        await bot.session.close()


async def _stop_server(server, stop):
    await stop.wait(); server.should_exit = True


async def _stop_dp(dp, stop):
    await stop.wait(); await dp.stop_polling()


if __name__ == "__main__":
    asyncio.run(main())
