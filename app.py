from __future__ import annotations
import hmac
from datetime import timedelta
from fastapi import FastAPI, Header, HTTPException
from sqlalchemy import text
from giftradar.config import get_settings
from giftradar.db import models as M
from giftradar.db.session import session

app = FastAPI(title="Gift Radar", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
async def health():
    """200 если жив процесс и доступна БД. Сканер показывается в теле, но не валит healthcheck."""
    cfg = get_settings()
    try:
        async with session() as s:
            await s.execute(text("select 1"))
            last = await s.get(M.ScannerState, "last_ok")
    except Exception:
        raise HTTPException(503, "db unavailable")
    scanner = "unknown"
    if last:
        from datetime import datetime
        age = (M.now() - datetime.fromisoformat(last.value["at"])).total_seconds()
        scanner = "ok" if age < cfg.SCAN_INTERVAL_SEC * 5 + 60 else "stale"
    return {"status": "ok", "scanner": scanner, "scanner_last_ok": last.value.get("at") if last else None}


def _auth(key: str | None):
    secret = get_settings().INTERNAL_API_KEY
    if not secret or not key or not hmac.compare_digest(key, secret):
        raise HTTPException(403, "forbidden")


@app.get("/internal/stats")
async def stats(x_api_key: str | None = Header(default=None)):
    _auth(x_api_key)
    from giftradar.db import repo
    async with session() as s:
        return {"users": await repo.count(s, M.User), "listings": await repo.count(s, M.Listing),
                "queue_pending": await repo.count(s, M.NotificationQueue, M.NotificationQueue.status == "pending")}
