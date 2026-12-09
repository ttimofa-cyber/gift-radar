"""Шаблоны сообщений продавцам: валидация и подстановка переменных (чистая логика)."""
from __future__ import annotations
import re

MAX_TEMPLATES = 12
MAX_TEMPLATE_LEN = 1000
MAX_NAME_LEN = 40
ALLOWED_VARS = ("gift", "price", "model", "owner", "number", "link")
_VAR_RE = re.compile(r"\{(\w+)\}")
MISSING = "—"


class TemplateError(ValueError):
    pass


def unknown_vars(text: str) -> list[str]:
    return sorted({m for m in _VAR_RE.findall(text) if m not in ALLOWED_VARS})


def validate(name: str, text: str) -> tuple[str, str]:
    name, text = (name or "").strip(), (text or "").strip()
    if not name or len(name) > MAX_NAME_LEN:
        raise TemplateError(f"Название: 1–{MAX_NAME_LEN} символов")
    if not text or len(text) > MAX_TEMPLATE_LEN:
        raise TemplateError(f"Текст: 1–{MAX_TEMPLATE_LEN} символов")
    bad = unknown_vars(text)
    if bad:
        raise TemplateError("Неизвестные переменные: " + ", ".join("{%s}" % b for b in bad))
    return name, text


def can_add(current_count: int) -> bool:
    return current_count < MAX_TEMPLATES


def render(text: str, data: dict) -> str:
    """Подставляет переменные. Отсутствующие данные -> «—», ничего не выдумываем."""
    def sub(m: re.Match) -> str:
        key = m.group(1)
        if key not in ALLOWED_VARS:
            return m.group(0)
        val = data.get(key)
        return MISSING if val in (None, "") else str(val)
    return _VAR_RE.sub(sub, text)
