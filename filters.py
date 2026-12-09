"""Фильтры объявлений: разбор /filter и сопоставление (чистая логика)."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from datetime import datetime

KEYS = {"name", "model", "min", "max", "nmin", "nmax", "seller"}


class FilterError(ValueError):
    pass


@dataclass
class Filter:
    name: str | None = None
    model: str | None = None
    min_price: float | None = None
    max_price: float | None = None
    min_number: int | None = None
    max_number: int | None = None
    seller: str | None = None

    def is_empty(self) -> bool:
        return all(v is None for v in asdict(self).values())

    def describe(self) -> str:
        parts = []
        if self.name: parts.append(f"подарок: {self.name}")
        if self.model: parts.append(f"модель: {self.model}")
        if self.min_price is not None: parts.append(f"от {self.min_price:g} TON")
        if self.max_price is not None: parts.append(f"до {self.max_price:g} TON")
        if self.min_number is not None: parts.append(f"№ от {self.min_number}")
        if self.max_number is not None: parts.append(f"№ до {self.max_number}")
        if self.seller: parts.append(f"продавец: {self.seller}")
        return "; ".join(parts) or "фильтры не заданы"


def parse(args: str, base: Filter | None = None) -> Filter:
    """'model=Diamond min=10 max=100' -> Filter. Значения с пробелами — в кавычках."""
    import shlex
    f = Filter(**asdict(base)) if base else Filter()
    try:
        tokens = shlex.split(args or "")
    except ValueError as e:
        raise FilterError("Не закрыты кавычки") from e
    for tok in tokens:
        if "=" not in tok:
            raise FilterError(f"Ожидается ключ=значение: {tok}")
        k, v = tok.split("=", 1)
        k, v = k.lower().strip(), v.strip()
        if k not in KEYS:
            raise FilterError(f"Неизвестный фильтр: {k}")
        if len(v) > 64:
            raise FilterError("Слишком длинное значение")
        try:
            if k == "name": f.name = v or None
            elif k == "model": f.model = v or None
            elif k == "seller": f.seller = v.lstrip("@").lower() or None
            elif k == "min": f.min_price = float(v)
            elif k == "max": f.max_price = float(v)
            elif k == "nmin": f.min_number = int(v)
            elif k == "nmax": f.max_number = int(v)
        except ValueError as e:
            raise FilterError(f"Неверное число в {k}") from e
    if f.min_price is not None and f.max_price is not None and f.min_price > f.max_price:
        raise FilterError("min больше max")
    if f.min_price is not None and f.min_price < 0:
        raise FilterError("Цена не может быть отрицательной")
    return f


def _has(hay: str | None, needle: str) -> bool:
    return hay is not None and needle.lower() in hay.lower()


def matches(f: Filter, listing: dict) -> bool:
    """Если поле объявления неизвестно (None), а фильтр по нему задан — не совпадает."""
    if f.name and not _has(listing.get("gift_title"), f.name): return False
    if f.model and not _has(listing.get("model"), f.model): return False
    if f.seller and (listing.get("seller_username") or "").lower() != f.seller: return False
    price, num = listing.get("price_ton"), listing.get("number")
    if f.min_price is not None and (price is None or price < f.min_price): return False
    if f.max_price is not None and (price is None or price > f.max_price): return False
    if f.min_number is not None and (num is None or num < f.min_number): return False
    if f.max_number is not None and (num is None or num > f.max_number): return False
    return True
