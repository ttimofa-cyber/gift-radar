"""Нормализованная модель объявления и стабильный ключ дедупликации."""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class ListingData:
    source: str
    external_id: str              # стабильный ID внутри источника
    gift_title: str | None = None
    model: str | None = None
    number: int | None = None
    price_ton: float | None = None
    price_stars: int | None = None
    seller_id: int | None = None
    seller_username: str | None = None
    url: str | None = None
    first_seen: datetime | None = None
    extra: dict = field(default_factory=dict)

    @property
    def dedupe_key(self) -> str:
        return f"{self.source}:{self.external_id}"

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in (
            "gift_title", "model", "number", "price_ton", "seller_username", "url")}


def tg_profile_url(username: str | None, user_id: int | None) -> str | None:
    if username:
        return f"https://t.me/{username.lstrip('@')}"
    if user_id:
        return f"tg://user?id={user_id}"
    return None
