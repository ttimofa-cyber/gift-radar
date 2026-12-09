from __future__ import annotations
from html import escape
from aiogram.types import InlineKeyboardButton as B, InlineKeyboardMarkup as KB
from giftradar.core.listing import tg_profile_url

MENU = [("🔴 Новые объявления", "new:0"), ("🔎 Поиск подарков", "search:0"), ("⭐ Избранное", "fav:0"),
        ("🔔 Мои уведомления", "notif"), ("⚙️ Фильтры", "filters"), ("💬 Шаблоны сообщений", "tpls"),
        ("💎 Подписка", "sub"), ("👤 Профиль", "profile"), ("📊 Статистика", "stats"), ("ℹ️ Помощь", "help")]


def main_menu() -> KB:
    rows = [[B(text=MENU[i][0], callback_data=MENU[i][1]), B(text=MENU[i + 1][0], callback_data=MENU[i + 1][1])]
            for i in range(0, len(MENU), 2)]
    return KB(inline_keyboard=rows)


def back(to: str = "menu") -> list[B]:
    return [B(text="◀️ Меню", callback_data=to)]


def card_text(l) -> str:
    lines = [f"💎 <b>{escape(l.gift_title or 'Подарок')}</b>"]
    if l.model: lines.append(f"🧬 Модель: {escape(l.model)}")
    if l.number is not None: lines.append(f"🔢 Номер: #{l.number}")
    if l.price_ton is not None: lines.append(f"💰 Цена: <b>{l.price_ton:g} TON</b>")
    elif l.price_stars is not None: lines.append(f"💰 Цена: <b>{l.price_stars} ⭐</b>")
    if l.seller_username: lines.append(f"👤 Продавец: @{escape(l.seller_username)}")
    lines.append(f"🕒 Появилось: {l.first_seen:%d.%m.%Y %H:%M} UTC")
    lines.append(f"🆔 {escape(l.source)}:{escape(l.external_id)}")
    return "\n".join(lines)


def card_kb(l, is_fav: bool) -> KB:
    rows = [[B(text="⭐ Убрать" if is_fav else "⭐ В избранное", callback_data=f"fv:{l.id}"),
             B(text="💬 Связаться", callback_data=f"ct:{l.id}")]]
    links = []
    if l.url: links.append(B(text="🔗 Объявление", url=l.url))
    prof = tg_profile_url(l.seller_username, None)
    if prof: links.append(B(text="👤 Профиль", url=prof))
    if links: rows.append(links)
    rows.append([B(text="📋 Копировать", callback_data=f"cp:{l.id}"), *back()])
    return KB(inline_keyboard=rows)


def pager(prefix: str, page: int, total: int, size: int = 5) -> list[B]:
    row = []
    if page > 0: row.append(B(text="◀️", callback_data=f"{prefix}:{page - 1}"))
    row.append(B(text=f"{page + 1}/{max(1, -(-total // size))}", callback_data="noop"))
    if (page + 1) * size < total: row.append(B(text="▶️", callback_data=f"{prefix}:{page + 1}"))
    return row
