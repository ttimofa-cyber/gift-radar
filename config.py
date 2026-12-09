from __future__ import annotations
from functools import lru_cache
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    BOT_TOKEN: str = ""
    DATABASE_URL: str = "sqlite+aiosqlite:///./local.db"
    ADMIN_IDS: str = ""
    RUN_MODE: str = "all"                 # all | bot | scanner | web
    PORT: int = 8080
    INTERNAL_API_KEY: str = ""            # секрет для /internal/*

    # MTProto (пользовательская сессия, только для сканера)
    TELEGRAM_API_ID: int = 0
    TELEGRAM_API_HASH: str = ""
    TELEGRAM_SESSION_STRING: str = ""
    SCAN_INTERVAL_SEC: int = 60
    SCAN_MIN_REQUEST_GAP_SEC: float = 1.0
    SCAN_PAGE_LIMIT: int = 50
    SCAN_MAX_PAGES_PER_GIFT: int = 4
    SCANNER_SOURCE: str = "mock"          # telegram | mock; безопасный режим до настройки сессии

    # Уведомления
    FREE_DAILY_NOTIFICATIONS: int = 20
    NOTIFY_PER_MINUTE: int = 20

    # Подписка / TON
    TON_PAYMENTS_ENABLED: bool = False
    TON_RECEIVE_ADDRESS: str = ""
    TON_API_BASE: str = "https://toncenter.com/api/v3"
    PAYMENT_TTL_MIN: int = 60
    PAYMENT_POLL_SEC: int = 30
    TON_API_KEY: str = ""
    PLANS_JSON: str = '{"pro_30":{"title":"Pro 30 дней","days":30,"price_ton":5},"pro_90":{"title":"Pro 90 дней","days":90,"price_ton":12}}'

    LOG_LEVEL: str = "INFO"

    @field_validator("DATABASE_URL")
    @classmethod
    def _fix_url(cls, v: str) -> str:
        # Railway отдаёт postgresql:// — SQLAlchemy async нужен драйвер asyncpg
        if v.startswith("postgres://"):
            v = "postgresql://" + v[len("postgres://"):]
        if v.startswith("postgresql://"):
            v = "postgresql+asyncpg://" + v[len("postgresql://"):]
        return v

    @property
    def admin_ids(self) -> set[int]:
        return {int(x) for x in self.ADMIN_IDS.replace(" ", "").split(",") if x.isdigit()}

    @property
    def plans(self) -> dict:
        import json
        return json.loads(self.PLANS_JSON)


@lru_cache
def get_settings() -> Settings:
    return Settings()
