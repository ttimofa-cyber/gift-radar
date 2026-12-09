from __future__ import annotations
import asyncio, logging
from sqlalchemy import text, select
from giftradar.config import Settings
from giftradar.core import filters as F
from giftradar.db import models as M, repo
from giftradar.db.session import session, engine
from giftradar.scanner.sources import Source

log = logging.getLogger(__name__)
LOCK_ID = 746_001   # postgres advisory lock: только один сканер


async def try_lock() -> object | None:
    """Возвращает соединение, держащее lock (None — сканер уже запущен). SQLite: без lock."""
    eng = engine()
    if eng.dialect.name != "postgresql":
        return object()
    conn = await eng.connect()
    ok = (await conn.execute(text("select pg_try_advisory_lock(:i)"), {"i": LOCK_ID})).scalar()
    if not ok:
        await conn.close(); return None
    return conn


async def scan_once(source: Source) -> tuple[int, int]:
    """Один проход: сохранить новые листинги и поставить уведомления в очередь."""
    async with session() as s:
        log_row = M.ScanLog()
        s.add(log_row); await s.commit()
        try:
            items = await source.fetch()
            new_rows = []
            for d in items:
                row, is_new = await repo.upsert_listing(s, d)
                if is_new:
                    new_rows.append(row)
            if new_rows:
                await _enqueue(s, new_rows)
            log_row.ok, log_row.fetched, log_row.new = True, len(items), len(new_rows)
            st = await s.get(M.ScannerState, "last_ok") or M.ScannerState(key="last_ok")
            st.value = {"at": M.now().isoformat(), "fetched": len(items)}
            s.add(st)
            return len(items), len(new_rows)
        except Exception as e:
            log_row.error = repr(e)[:1000]
            raise
        finally:
            log_row.finished_at = M.now()
            await s.commit()


async def _enqueue(s, new_rows):
    users = await repo.notify_candidates(s)
    for uid, data in users:
        f = F.Filter(**(data or {}))
        for l in new_rows:
            if F.matches(f, repo.listing_dict(l)):
                await repo.enqueue(s, uid, l.id)


async def run_forever(cfg: Settings, source: Source, stop: asyncio.Event, on_error=None):
    lock = await try_lock()
    if lock is None:
        log.warning("Другой сканер уже работает — этот экземпляр простаивает")
        await stop.wait(); return
    backoff = 5
    try:
        while not stop.is_set():
            try:
                fetched, new = await scan_once(source)
                log.info("scan ok fetched=%s new=%s", fetched, new)
                backoff = 5
                delay = cfg.SCAN_INTERVAL_SEC
            except Exception as e:
                log.exception("scan failed")
                if on_error:
                    await on_error(f"Сканер: {e!r}")
                delay, backoff = backoff, min(backoff * 2, 600)
            try:
                await asyncio.wait_for(stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass
    finally:
        await source.close()
        if hasattr(lock, "close"):
            await lock.close()
