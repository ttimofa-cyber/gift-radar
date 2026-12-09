from __future__ import annotations
import logging
from html import escape
from aiogram import Router, F as AF
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, InlineKeyboardButton as B, InlineKeyboardMarkup as KB
from sqlalchemy import select, func
from giftradar.config import get_settings
from giftradar.core import filters as Flt, templates as T, subscriptions as S
from giftradar.db import models as M, repo
from giftradar.db.session import session
from giftradar.bot import views as V

log = logging.getLogger(__name__)
router = Router()
HELP = ("ℹ️ <b>Gift Radar</b> отслеживает объявления о продаже NFT-подарков.\n\n"
        "/filter model=Diamond min=10 max=100 — задать фильтр\n/filter clear — сбросить\n"
        "Ключи: name, model, min, max, nmin, nmax, seller\n\n"
        "Бот <b>не пишет продавцам сам</b>: он готовит текст, отправляете вы.")


class TplForm(StatesGroup):
    name = State()
    text = State()


async def _edit(c: CallbackQuery, text: str, kb: KB | None = None):
    try:
        await c.message.edit_text(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
    except Exception:
        await c.message.answer(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
    await c.answer()


@router.message(Command("start"))
async def start(m: Message, state: FSMContext):
    await state.clear()
    async with session() as s:
        _, created = await repo.ensure_user(s, m.from_user.id, m.from_user.username)
    await m.answer("🔷 <b>Gift Radar</b> — радар NFT-подарков Telegram.\nВыберите раздел:",
                   reply_markup=V.main_menu(), parse_mode="HTML")


@router.callback_query(AF.data == "menu")
async def menu(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await _edit(c, "🔷 <b>Gift Radar</b>\nВыберите раздел:", V.main_menu())


@router.callback_query(AF.data == "noop")
async def noop(c: CallbackQuery):
    await c.answer()


@router.callback_query(AF.data == "help")
async def help_(c: CallbackQuery):
    await _edit(c, HELP, KB(inline_keyboard=[V.back()]))


# ---------- списки ----------
async def _show_list(c: CallbackQuery, kind: str, page: int):
    uid = c.from_user.id
    async with session() as s:
        await repo.ensure_user(s, uid, c.from_user.username)
        if kind == "fav":
            rows, total = await repo.favorites(s, uid, page)
        else:
            f = await repo.get_filter(s, uid) if kind == "search" else None
            rows, total = await repo.list_listings(s, f, "date", page)
    title = {"new": "🔴 Новые объявления", "search": "🔎 Поиск", "fav": "⭐ Избранное"}[kind]
    if not rows:
        return await _edit(c, f"{title}\n\nПока ничего нет.", KB(inline_keyboard=[V.back()]))
    kb = [[B(text=f"{(l.gift_title or 'Подарок')} #{l.number or '?'} · "
                  f"{(str(l.price_ton) + ' TON') if l.price_ton is not None else '—'}",
             callback_data=f"cd:{l.id}")] for l in rows]
    kb += [V.pager(kind, page, total), V.back()]
    await _edit(c, f"{title} (всего: {total})", KB(inline_keyboard=kb))


@router.callback_query(AF.data.startswith("new:"))
async def list_new(c: CallbackQuery):
    await _show_list(c, "new", int(c.data.split(":")[1]))


@router.callback_query(AF.data.startswith("search:"))
async def list_search(c: CallbackQuery):
    await _show_list(c, "search", int(c.data.split(":")[1]))


@router.callback_query(AF.data.startswith("fav:"))
async def list_fav(c: CallbackQuery):
    await _show_list(c, "fav", int(c.data.split(":")[1]))


@router.callback_query(AF.data.startswith("cd:"))
async def card(c: CallbackQuery):
    lid = int(c.data[3:])
    async with session() as s:
        l = await s.get(M.Listing, lid)
        if not l:
            return await c.answer("Объявление не найдено", show_alert=True)
        fav = await repo.count(s, M.Favorite, M.Favorite.user_id == c.from_user.id, M.Favorite.listing_id == lid) > 0
        v = await s.get(M.ViewedListing, (c.from_user.id, lid))
        if not v:
            s.add(M.ViewedListing(user_id=c.from_user.id, listing_id=lid)); await s.commit()
    await _edit(c, V.card_text(l), V.card_kb(l, fav))


@router.callback_query(AF.data.startswith("fv:"))
async def fav(c: CallbackQuery):
    lid = int(c.data[3:])
    async with session() as s:
        on = await repo.toggle_favorite(s, c.from_user.id, lid)
    await c.answer("Добавлено в избранное ⭐" if on else "Убрано из избранного")


@router.callback_query(AF.data.startswith("cp:"))
async def copy_info(c: CallbackQuery):
    async with session() as s:
        l = await s.get(M.Listing, int(c.data[3:]))
    if not l:
        return await c.answer("Не найдено", show_alert=True)
    txt = " | ".join(x for x in [l.gift_title, f"#{l.number}" if l.number is not None else None, l.model,
                                  f"{l.price_ton:g} TON" if l.price_ton is not None else None, l.url] if x)
    await c.message.answer(f"<code>{escape(txt)}</code>", parse_mode="HTML")
    await c.answer("Нажмите на текст, чтобы скопировать")


# ---------- связаться: подготовка текста ----------
@router.callback_query(AF.data.startswith("ct:"))
async def contact(c: CallbackQuery):
    lid = int(c.data[3:])
    async with session() as s:
        tpls = await repo.templates(s, c.from_user.id)
        u = await s.get(M.User, c.from_user.id)
        l = await s.get(M.Listing, lid)
    if not tpls:
        return await _edit(c, "💬 У вас нет шаблонов. Создайте в разделе «Шаблоны сообщений».",
                           KB(inline_keyboard=[[B(text="💬 Шаблоны", callback_data="tpls")], V.back()]))
    kb = [[B(text=("✅ " if t.id == u.default_template_id else "") + t.name, callback_data=f"pv:{lid}:{t.id}")] for t in tpls]
    await _edit(c, "Выберите шаблон:", KB(inline_keyboard=kb + [V.back(f"cd:{lid}")]))


@router.callback_query(AF.data.startswith("pv:"))
async def preview(c: CallbackQuery):
    _, lid, tid = c.data.split(":")
    async with session() as s:
        l, t = await s.get(M.Listing, int(lid)), await s.get(M.Template, int(tid))
    if not l or not t or t.user_id != c.from_user.id:
        return await c.answer("Не найдено", show_alert=True)
    data = {"gift": l.gift_title, "price": f"{l.price_ton:g}" if l.price_ton is not None else None,
            "model": l.model, "owner": f"@{l.seller_username}" if l.seller_username else None,
            "number": l.number, "link": l.url}
    body = T.render(t.text, data)
    rows = []
    if l.seller_username:
        rows.append([B(text="💬 Открыть чат", url=f"https://t.me/{l.seller_username}")])
    else:
        body += "\n\n⚠️ Username продавца недоступен."
    await c.message.answer(f"📝 Готовое сообщение (отправьте сами):\n\n<code>{escape(body)}</code>",
                           parse_mode="HTML", reply_markup=KB(inline_keyboard=rows) if rows else None)
    await c.answer()


# ---------- шаблоны ----------
@router.callback_query(AF.data == "tpls")
async def tpls(c: CallbackQuery):
    async with session() as s:
        await repo.ensure_user(s, c.from_user.id, c.from_user.username)
        items, u = await repo.templates(s, c.from_user.id), await s.get(M.User, c.from_user.id)
    kb = [[B(text=("✅ " if t.id == u.default_template_id else "") + t.name, callback_data=f"tv:{t.id}")] for t in items]
    if T.can_add(len(items)):
        kb.append([B(text="➕ Новый шаблон", callback_data="tn")])
    await _edit(c, f"💬 <b>Шаблоны</b> ({len(items)}/{T.MAX_TEMPLATES})\nПеременные: "
                   + " ".join("{%s}" % v for v in T.ALLOWED_VARS), KB(inline_keyboard=kb + [V.back()]))


@router.callback_query(AF.data.startswith("tv:"))
async def tpl_view(c: CallbackQuery):
    tid = int(c.data[3:])
    async with session() as s:
        t = await s.get(M.Template, tid)
    if not t or t.user_id != c.from_user.id:
        return await c.answer("Не найдено", show_alert=True)
    kb = [[B(text="✅ По умолчанию", callback_data=f"td:{tid}"), B(text="✏️ Изменить", callback_data=f"te:{tid}")],
          [B(text="🗑 Удалить", callback_data=f"tx:{tid}")], V.back("tpls")]
    await _edit(c, f"<b>{escape(t.name)}</b>\n\n{escape(t.text)}", KB(inline_keyboard=kb))


@router.callback_query(AF.data.startswith("td:"))
async def tpl_default(c: CallbackQuery):
    async with session() as s:
        ok = await repo.set_default_template(s, c.from_user.id, int(c.data[3:]))
    await c.answer("Шаблон по умолчанию выбран" if ok else "Не найдено")


@router.callback_query(AF.data.startswith("tx:"))
async def tpl_del(c: CallbackQuery):
    async with session() as s:
        ok = await repo.delete_template(s, c.from_user.id, int(c.data[3:]))
    await c.answer("Удалено" if ok else "Не найдено")
    await tpls(c)


@router.callback_query(AF.data == "tn")
async def tpl_new(c: CallbackQuery, state: FSMContext):
    await state.set_state(TplForm.name); await state.update_data(edit=None)
    await c.message.answer("Введите название шаблона:"); await c.answer()


@router.callback_query(AF.data.startswith("te:"))
async def tpl_edit(c: CallbackQuery, state: FSMContext):
    await state.set_state(TplForm.name); await state.update_data(edit=int(c.data[3:]))
    await c.message.answer("Введите новое название шаблона (можно прежнее):"); await c.answer()


@router.message(StateFilter(TplForm.name), AF.text)
async def tpl_name(m: Message, state: FSMContext):
    await state.update_data(name=m.text.strip()); await state.set_state(TplForm.text)
    await m.answer("Введите текст. Переменные: " + " ".join("{%s}" % v for v in T.ALLOWED_VARS))


@router.message(StateFilter(TplForm.text), AF.text)
async def tpl_text(m: Message, state: FSMContext):
    d = await state.get_data()
    try:
        async with session() as s:
            if d.get("edit"):
                await repo.edit_template(s, m.from_user.id, d["edit"], d["name"], m.text)
            else:
                await repo.add_template(s, m.from_user.id, d["name"], m.text)
    except T.TemplateError as e:
        await state.clear(); return await m.answer(f"❌ {e}", reply_markup=V.main_menu())
    await state.clear()
    await m.answer("✅ Шаблон сохранён", reply_markup=V.main_menu())


# ---------- фильтры ----------
@router.message(Command("filter"))
async def filter_cmd(m: Message, command: CommandObject):
    arg = (command.args or "").strip()
    async with session() as s:
        await repo.ensure_user(s, m.from_user.id, m.from_user.username)
        if arg == "clear":
            await repo.set_filter(s, m.from_user.id, Flt.Filter())
            return await m.answer("🧹 Фильтры сброшены")
        cur = await repo.get_filter(s, m.from_user.id)
        if not arg:
            return await m.answer(f"⚙️ Текущие фильтры: {cur.describe()}")
        try:
            new = Flt.parse(arg, cur)
        except Flt.FilterError as e:
            return await m.answer(f"❌ {e}")
        await repo.set_filter(s, m.from_user.id, new)
    await m.answer(f"✅ Фильтры: {new.describe()}")


@router.callback_query(AF.data == "filters")
async def filters_menu(c: CallbackQuery):
    async with session() as s:
        cur = await repo.get_filter(s, c.from_user.id)
    await _edit(c, f"⚙️ <b>Фильтры</b>\n{escape(cur.describe())}\n\nИзменить: <code>/filter model=Diamond min=10 max=100</code>\n"
                   "Сбросить: <code>/filter clear</code>", KB(inline_keyboard=[V.back()]))


# ---------- уведомления / профиль / статистика / подписка ----------
@router.callback_query(AF.data == "notif")
async def notif(c: CallbackQuery):
    async with session() as s:
        await repo.ensure_user(s, c.from_user.id, c.from_user.username)
        ns = await s.get(M.NotificationSettings, c.from_user.id)
        enabled = ns.enabled
    kb = [[B(text="🔕 Выключить" if enabled else "🔔 Включить", callback_data="notif_t")], V.back()]
    await _edit(c, f"🔔 Уведомления: <b>{'включены' if enabled else 'выключены'}</b>\n"
                   "Приходят только объявления, подходящие под ваши фильтры.", KB(inline_keyboard=kb))


@router.callback_query(AF.data == "notif_t")
async def notif_toggle(c: CallbackQuery):
    async with session() as s:
        ns = await s.get(M.NotificationSettings, c.from_user.id)
        ns.enabled = not ns.enabled
        await s.commit()
    await notif(c)


@router.callback_query(AF.data == "profile")
async def profile(c: CallbackQuery):
    uid = c.from_user.id
    async with session() as s:
        u, _ = await repo.ensure_user(s, uid, c.from_user.username)
        sub, ns, f = await s.get(M.Subscription, uid), await s.get(M.NotificationSettings, uid), await repo.get_filter(s, uid)
        nf = await repo.count(s, M.Favorite, M.Favorite.user_id == uid)
        nt = await repo.count(s, M.Template, M.Template.user_id == uid)
    active = S.is_active(sub.expires_at)
    await _edit(c, f"👤 <b>Профиль</b>\n🆔 {uid}\n📅 Регистрация: {u.created_at:%d.%m.%Y}\n"
                   f"💎 Тариф: {escape(sub.plan) if active else 'free'}"
                   + (f" до {sub.expires_at:%d.%m.%Y}" if active else "") +
                   f"\n⭐ Избранное: {nf}\n💬 Шаблоны: {nt}/{T.MAX_TEMPLATES}\n"
                   f"🔔 Уведомления: {'вкл' if ns.enabled else 'выкл'}\n⚙️ Фильтры: {escape(f.describe())}",
              KB(inline_keyboard=[V.back()]))


@router.callback_query(AF.data == "stats")
async def stats(c: CallbackQuery):
    async with session() as s:
        n_l, n_u = await repo.count(s, M.Listing), await repo.count(s, M.User)
        day = await repo.count(s, M.Listing, M.Listing.first_seen >= M.now() - __import__("datetime").timedelta(days=1))
        n_n = await repo.count(s, M.NotificationQueue, M.NotificationQueue.status == "sent")
        last = await s.get(M.ScannerState, "last_ok")
    await _edit(c, f"📊 <b>Статистика</b>\nОбъявлений отслежено: {n_l}\nНовых за 24 ч: {day}\n"
                   f"Пользователей: {n_u}\nУведомлений отправлено: {n_n}\n"
                   f"Последнее успешное сканирование: {last.value.get('at', '—')[:19] if last else '—'}",
              KB(inline_keyboard=[V.back()]))


@router.callback_query(AF.data == "sub")
async def sub(c: CallbackQuery):
    from giftradar.ton import service as ton
    cfg = get_settings()
    lines = ["💎 <b>Подписка</b>", f"Free: до {cfg.FREE_DAILY_NOTIFICATIONS} уведомлений в сутки"]
    lines += [f"{escape(p['title'])}: {p['price_ton']} TON, безлимит уведомлений" for p in cfg.plans.values()]
    kb = []
    if ton.ready(cfg):
        kb = [[B(text=f"💳 {p['title']} — {p['price_ton']} TON", callback_data=f"bp:{k}")] for k, p in cfg.plans.items()]
    else:
        lines += ["", "⏳ Оплата TON пока отключена. Подписку может выдать администратор."]
    await _edit(c, "\n".join(lines), KB(inline_keyboard=kb + [V.back()]))


@router.callback_query(AF.data.startswith("bp:"))
async def buy(c: CallbackQuery):
    from giftradar.ton import service as ton
    cfg = get_settings()
    try:
        async with session() as s:
            await repo.ensure_user(s, c.from_user.id, c.from_user.username)
            p = await ton.create_payment(s, cfg, c.from_user.id, c.data[3:])
    except (ton.PaymentsDisabled, ValueError) as e:
        return await c.answer(str(e), show_alert=True)
    text = (f"💳 <b>Счёт #{p.id}</b>\nТариф: {escape(cfg.plans[p.plan]['title'])}\n"
            f"Сумма: <b>{p.amount_nano / 1e9:g} TON</b> (не меньше)\n"
            f"Адрес:\n<code>{escape(cfg.TON_RECEIVE_ADDRESS)}</code>\n"
            f"Комментарий (обязательно!):\n<code>{p.memo}</code>\n\n"
            f"Без точного комментария платёж не засчитается. Счёт действует {cfg.PAYMENT_TTL_MIN} мин. "
            "После перевода нажмите «Проверить» (подтверждение занимает 1–2 минуты).")
    from urllib.parse import quote
    pay_url = f"https://app.tonkeeper.com/transfer/{cfg.TON_RECEIVE_ADDRESS}?amount={p.amount_nano}&text={quote(p.memo)}"
    text += "\n\nПодписка активируется автоматически после подтверждения перевода."
    await _edit(c, text, KB(inline_keyboard=[[B(text="💎 Оплатить в Tonkeeper", url=pay_url)],
                                             [B(text="🔄 Проверить оплату", callback_data=f"pc:{p.id}")], V.back("sub")]))


@router.callback_query(AF.data.startswith("pc:"))
async def pay_check(c: CallbackQuery):
    from giftradar.ton import service as ton
    from giftradar.ton.client import fetch_recent
    cfg = get_settings()
    async with session() as s:
        p = await s.get(M.Payment, int(c.data[3:]))
        if not p or p.user_id != c.from_user.id:
            return await c.answer("Счёт не найден", show_alert=True)
        try:
            txs = await fetch_recent(cfg) if p.status == "pending" else []
        except Exception:
            log.exception("ton api")
            return await c.answer("TON API недоступен, попробуйте позже. Платёж не потерян.", show_alert=True)
        status = await ton.check_payment(s, cfg, p, txs)
        sub_ = await s.get(M.Subscription, c.from_user.id)
    if status == "verified":
        return await _edit(c, f"✅ Оплата подтверждена. Подписка до {sub_.expires_at:%d.%m.%Y}.", KB(inline_keyboard=[V.back()]))
    msgs = {"pending": "⏳ Платёж пока не найден. Подождите 1–2 минуты и нажмите снова.",
            "expired": "⌛ Счёт истёк. Создайте новый.", "rejected": "❌ Платёж отклонён."}
    hint = {"amount_too_low": "Сумма меньше счёта.", "wrong_destination": "Перевод на другой адрес.",
            "transaction_failed": "Транзакция неуспешна."}.get(p.verdict or "", "")
    await c.answer((msgs.get(status, status) + " " + hint).strip(), show_alert=True)


# ---------- админ ----------
def _is_admin(uid: int) -> bool:
    return uid in get_settings().admin_ids


@router.message(Command("grant"))
async def grant(m: Message, command: CommandObject):
    if not _is_admin(m.from_user.id):
        return await m.answer("⛔ Нет доступа")
    parts = (command.args or "").split()
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return await m.answer("Использование: /grant USER_ID DAYS")
    uid, days = map(int, parts)
    try:
        async with session() as s:
            sub_ = await repo.grant(s, m.from_user.id, uid, days)
    except (LookupError, ValueError) as e:
        return await m.answer(f"❌ {e}")
    await m.answer(f"✅ Подписка пользователя {uid} до {sub_.expires_at:%d.%m.%Y %H:%M} UTC")


@router.message(Command("admin"))
async def admin(m: Message):
    if not _is_admin(m.from_user.id):
        return await m.answer("⛔ Нет доступа")
    async with session() as s:
        users = await repo.count(s, M.User)
        listings = await repo.count(s, M.Listing)
        queue = await repo.count(s, M.NotificationQueue, M.NotificationQueue.status == "pending")
        paid = await repo.count(s, M.Subscription, M.Subscription.expires_at > M.now())
        errs = (await s.execute(select(M.ScanLog).where(M.ScanLog.ok.is_(False)).order_by(M.ScanLog.id.desc()).limit(3))).scalars().all()
    await m.answer(f"🛠 Админ\nПользователей: {users}\nАктивных подписок: {paid}\nОбъявлений: {listings}\n"
                   f"Очередь уведомлений: {queue}\nПоследние ошибки сканера:\n"
                   + ("\n".join(f"• {e.started_at:%d.%m %H:%M} {escape((e.error or '')[:80])}" for e in errs) or "—"),
                   parse_mode="HTML")


@router.message(Command("payments"))
async def payments_admin(m: Message):
    if not _is_admin(m.from_user.id):
        return await m.answer("⛔ Нет доступа")
    async with session() as s:
        rows = (await s.execute(select(M.Payment).order_by(M.Payment.id.desc()).limit(10))).scalars().all()
    await m.answer("💳 Последние платежи:\n" + ("\n".join(
        f"#{p.id} u{p.user_id} {p.plan} {p.amount_nano / 1e9:g} TON {p.status} {p.verdict or ''}" for p in rows) or "—"))


@router.message(Command("num"))
async def by_number(m: Message, command: CommandObject):
    if not (command.args or "").strip().isdigit():
        return await m.answer("Использование: /num 1234")
    n = int(command.args.strip())
    async with session() as s:
        rows, total = await repo.list_listings(s, Flt.Filter(min_number=n, max_number=n), "price", 0, 5)
    if not rows:
        return await m.answer("Ничего не найдено")
    kb = [[B(text=f"{l.gift_title or 'Подарок'} #{l.number} · {l.price_ton if l.price_ton is not None else '—'} TON",
             callback_data=f"cd:{l.id}")] for l in rows]
    await m.answer(f"🔎 Найдено: {total}", reply_markup=KB(inline_keyboard=kb))


@router.message(Command("export"))
async def export_fav(m: Message):
    from aiogram.types import BufferedInputFile
    async with session() as s:
        rows, _ = await repo.favorites(s, m.from_user.id, 0, 1000)
    if not rows:
        return await m.answer("Избранное пусто")
    txt = "\n".join(" | ".join(x for x in [l.gift_title, f"#{l.number}" if l.number is not None else None, l.model,
                                            f"{l.price_ton:g} TON" if l.price_ton is not None else None, l.url] if x) for l in rows)
    await m.answer_document(BufferedInputFile(txt.encode(), "favorites.txt"))
