from __future__ import annotations

from decimal import Decimal
from typing import Any, Iterable, Optional

from aiogram.types import InlineKeyboardMarkup
from moneyed import Currency, Money

from core.services.guest_payments import (
    FeeConfig,
    format_decimal_plain,
    format_minor_units,
    format_money_amount,
)
from bot.ui import btn, esc, kb, local_time_html

INPUT_TIMEOUT_S = 300
CONFIRM_TIMEOUT_S = 300
EPHEMERAL_TTL_S = 600
PAGE_SIZE = 10
MAX_MESSAGE_CHARS = 3700

MENU_CB = "guest_payments:menu"
COLLECTIONS_CB = "guest_payments:collections"
COLLECTION_PREFIX = "guest_payments:col:"
PDF_CB = "guest_payments:pdf"
MANUAL_CB = "guest_payments:manual"
BACK_ADMIN_CB = "guest_payments:back_admin"
CLOSE_CB = "guest_payments:close"
PAID_PREFIX = "guest_payments:paid:"
UNPAID_PREFIX = "guest_payments:unpaid:"
CXL_PREFIX = "guest_payments:cxl:"
CXL_OK_PREFIX = "guest_payments:cxl_ok:"
CXL_NO_PREFIX = "guest_payments:cxl_no:"
CONFIRM_PREFIX = "guest_payments:confirm:"
SECOND_SKIP_PREFIX = "guest_payments:second_skip:"

NO_COLLECTIONS_TEXT = "Сборы не созданы — создайте в Mini App."
COLLECTION_UNAVAILABLE_TEXT = "Сбор недоступен."
FEE_CHANGED_TEXT = (
    "Параметры сбора изменились. Загрузите выписку заново."
)
STALE_TEXT = "Сессия устарела или время ожидания истекло."
NOT_ADMIN_TEXT = "Недостаточно прав."
PRIVATE_ONLY_TEXT = "Только в личном чате."


def confirm_callback(token: str, row_key: str, choice: str) -> str:
    return f"{CONFIRM_PREFIX}{token}:{row_key}:{choice}"


def second_skip_callback(token: str, row_index: int) -> str:
    return f"{SECOND_SKIP_PREFIX}{token}:{int(row_index)}"


def format_user_label(user: Any) -> str:
    if user is None:
        return "—"
    first = str(getattr(user, "first_name", "") or "").strip()
    last = str(getattr(user, "last_name", "") or "").strip()
    name = " ".join(part for part in (first, last) if part).strip()
    username = str(getattr(user, "username", "") or "").strip()
    if username:
        username = username if username.startswith("@") else f"@{username}"
    parts: list[str] = []
    if name:
        parts.append(name)
    if username:
        parts.append(username)
    if parts:
        return " ".join(parts)
    return f"id {getattr(user, 'user_id', getattr(user, 'id', '—'))}"


def format_utc_time(value: Any) -> str:
    if value is None:
        return "—"
    try:
        if getattr(value, "tzinfo", None) is None:
            from datetime import UTC

            ts = int(value.replace(tzinfo=UTC).timestamp())
        else:
            ts = int(value.timestamp())
        return local_time_html(ts)
    except Exception:
        return esc(value)


def format_totals(totals_minor: dict[str, int]) -> str:
    if not totals_minor:
        return "0"
    parts = [
        format_minor_units(total, code)
        for code, total in sorted(totals_minor.items())
    ]
    return ", ".join(parts)


def collections_text(collections: Iterable[Any]) -> str:
    items = list(collections)
    lines = ["💰 <b>Сборы</b>", ""]
    if not items:
        lines.append(NO_COLLECTIONS_TEXT)
        return "\n".join(lines)
    lines.append("Выберите сбор.")
    lines.append("")
    for item in items:
        collection = item.collection
        lines.append(
            f"• <b>{esc(collection.title)}</b> — оплатили "
            f"<b>{int(item.paid_count)}</b> из "
            f"<b>{int(item.participants_count)}</b>"
        )
    return "\n".join(lines)


def collections_keyboard(
    collections: Iterable[Any], *, can_back_admin: bool
) -> InlineKeyboardMarkup:
    items = list(collections)
    rows: list[list[Any]] = []
    for item in items:
        collection = item.collection
        title = str(collection.title)
        if len(title) > 32:
            title = title[:31].rstrip() + "…"
        rows.append(
            [
                btn(
                    f"📁 {title} · {int(item.paid_count)}/{int(item.participants_count)}",
                    callback_data=f"{COLLECTION_PREFIX}{int(collection.id)}",
                )
            ]
        )
    if items:
        rows.append(
            [btn("🔄 Обновить", callback_data=COLLECTIONS_CB)]
        )
    bottom = [btn("✖️ Закрыть", callback_data=CLOSE_CB)]
    if can_back_admin:
        bottom.insert(
            0,
            btn("⬅️ В админ-панель", callback_data=BACK_ADMIN_CB),
        )
    rows.append(bottom)
    return kb(*rows)


def menu_text(
    fee: FeeConfig,
    *,
    collection_title: str,
    unique_payers: int,
    totals_minor: dict[str, int],
    anonymous_halves: int,
    unpaid_count: int,
) -> str:
    lines = [
        "💰 <b>Оплаты гостей</b>",
        f"Сбор: <b>{esc(collection_title)}</b>",
        "",
        f"Взнос: <b>{esc(fee.format_fee())}</b>",
        f"Оплатили: <b>{int(unique_payers)}</b>",
        f"Сумма оплат: <b>{esc(format_totals(totals_minor))}</b>",
        f"Анонимных половин 2×: <b>{int(anonymous_halves)}</b>",
        f"Не оплатили: <b>{int(unpaid_count)}</b>",
        "",
        "Выберите действие.",
    ]
    return "\n".join(lines)


def menu_keyboard(*, can_back_admin: bool) -> InlineKeyboardMarkup:
    bottom = [btn("✖️ Закрыть", callback_data=CLOSE_CB)]
    if can_back_admin:
        bottom.insert(
            0,
            btn("⬅️ В админ-панель", callback_data=BACK_ADMIN_CB),
        )
    return kb(
        [
            btn(
                "📄 Загрузить PDF",
                callback_data=PDF_CB,
                style="primary",
            ),
            btn("✏️ Ручной ввод", callback_data=MANUAL_CB),
        ],
        [
            btn("✅ Оплатившие", callback_data=f"{PAID_PREFIX}0"),
            btn("⏳ Не оплатили", callback_data=f"{UNPAID_PREFIX}0"),
        ],
        [btn("⬅️ К списку сборов", callback_data=COLLECTIONS_CB)],
        bottom,
    )


def pdf_prompt_text(
    fee: FeeConfig, *, collection_title: Optional[str] = None
) -> str:
    lines = ["📄 <b>Загрузка выписки</b>", ""]
    if collection_title:
        lines.append(f"Сбор: <b>{esc(collection_title)}</b>")
    lines.extend(
        [
            "Отправьте PDF-выписку Kaspi (до 20 МиБ) в этот чат.",
            f"Взнос: {esc(fee.format_fee())}",
            "В обработку попадут только входящие пополнения.",
        ]
    )
    return "\n".join(lines)


def manual_prompt_text(
    fee: FeeConfig,
    *,
    notice: Optional[str] = None,
    collection_title: Optional[str] = None,
) -> str:
    lines = ["✍️ <b>Ручной ввод оплаты</b>", ""]
    if collection_title:
        lines.append(f"Сбор: <b>{esc(collection_title)}</b>")
        lines.append("")
    if notice:
        lines.extend([esc(notice), ""])
    lines.extend(
        [
            "Отправьте @username, имя, имя и фамилию или фамилия и имя.",
            f"Взнос: {esc(fee.format_fee())}",
        ]
    )
    return "\n".join(lines)


def second_prompt_text(
    fee: FeeConfig,
    *,
    first_label: str,
    amount_text: str,
    notice: Optional[str] = None,
) -> str:
    lines = ["👥 <b>Второй участник перевода 2×</b>", ""]
    if notice:
        lines.extend([esc(notice), ""])
    lines.extend(
        [
            f"Первый участник: {esc(first_label)}",
            f"Сумма перевода: <b>{esc(amount_text)}</b>",
            f"Взнос: {esc(fee.format_fee())}",
            "",
            "Отправьте @username, имя или фамилию второго участника.",
            "Если второго участника нет — пропустите шаг.",
        ]
    )
    return "\n".join(lines)


def second_prompt_keyboard(
    token: str, row_index: int
) -> InlineKeyboardMarkup:
    return kb(
        [
            btn(
                "⏭ Пропустить",
                callback_data=second_skip_callback(token, row_index),
            )
        ]
    )


def confirm_keyboard(token: str, row_key: str) -> InlineKeyboardMarkup:
    return kb(
        [
            btn(
                "✅ Да",
                callback_data=confirm_callback(token, row_key, "y"),
                style="success",
            ),
            btn(
                "❌ Нет",
                callback_data=confirm_callback(token, row_key, "n"),
                style="danger",
            ),
        ]
    )


def pdf_confirm_text(
    *,
    candidate_label: str,
    entry_amount_text: str,
    fee: FeeConfig,
    guests_covered: int,
    details_raw: str,
    date_text: str,
) -> str:
    kind = "2× (за двоих)" if guests_covered == 2 else "1×"
    lines = [
        "Подтвердить оплату из выписки?",
        "",
        f"Плательщик: <b>{esc(candidate_label)}</b>",
        f"Сумма перевода: <b>{esc(entry_amount_text)}</b>",
        f"Взнос: {esc(fee.format_fee())} · тип <b>{kind}</b>",
        f"Дата: {esc(date_text)}",
        f"Детали: {esc(details_raw or '—')}",
    ]
    if guests_covered == 2:
        lines.append(
            "После подтверждения будет запрос второго участника."
        )
    return "\n".join(lines)


def manual_confirm_text(
    *,
    candidate_label: str,
    query_text: str,
    fee: FeeConfig,
) -> str:
    return "\n".join(
        [
            "Подтвердить ручную оплату?",
            "",
            f"Плательщик: <b>{esc(candidate_label)}</b>",
            f"Взнос: <b>{esc(fee.format_fee())}</b>",
            f"Введено: {esc(query_text or '—')}",
        ]
    )


def second_confirm_text(
    *,
    candidate_label: str,
    fee: FeeConfig,
    amount_text: str,
    first_label: str,
) -> str:
    return "\n".join(
        [
            f"{esc(candidate_label)} — второй участник перевода "
            f"<b>{esc(amount_text)}</b>?",
            "",
            f"Первый участник: {esc(first_label)}",
            f"Взнос: {esc(fee.format_fee())} (2×)",
        ]
    )


def cancel_confirm_text(
    *,
    payment_line: str,
    amount_text: str,
    created_text: str,
) -> str:
    return "\n".join(
        [
            "Отменить эту оплату?",
            "",
            payment_line,
            f"Сумма: <b>{esc(amount_text)}</b>",
            f"Создана: {created_text}",
            "",
            "После отмены плательщик снова попадёт в «Не оплатившие».",
        ]
    )


def cancel_confirm_keyboard(
    payment_id: int, page: int
) -> InlineKeyboardMarkup:
    return kb(
        [
            btn(
                "✅ Да, отменить",
                callback_data=f"{CXL_OK_PREFIX}{int(payment_id)}:{int(page)}",
                style="danger",
            ),
            btn(
                "❌ Нет",
                callback_data=f"{CXL_NO_PREFIX}{int(page)}",
                style="primary",
            ),
        ]
    )


def list_keyboard(
    *,
    prefix: str,
    page: int,
    pages: int,
    row_buttons: Iterable[list[Any]] = (),
) -> InlineKeyboardMarkup:
    rows: list[list[Any]] = [list(row) for row in row_buttons if row]
    nav_row = []
    if page > 0:
        nav_row.append(
            btn("‹ Назад", callback_data=f"{prefix}{page - 1}")
        )
    if page + 1 < pages:
        nav_row.append(
            btn("Вперёд ›", callback_data=f"{prefix}{page + 1}")
        )
    if nav_row:
        rows.append(nav_row)
    rows.append(
        [
            btn("⬅️ В меню", callback_data=MENU_CB),
            btn("🔄 Обновить", callback_data=f"{prefix}{page}"),
        ]
    )
    rows.append([btn("✖️ Закрыть", callback_data=CLOSE_CB)])
    return kb(*rows)


def page_count(total: int, page_size: int = PAGE_SIZE) -> int:
    if total <= 0:
        return 1
    return (int(total) + int(page_size) - 1) // int(page_size)


def clamp_page(page: int, total: int, page_size: int = PAGE_SIZE) -> int:
    pages = page_count(total, page_size)
    value = int(page)
    if value < 0:
        return 0
    if value >= pages:
        return pages - 1
    return value


def list_page_text(
    *,
    title: str,
    intro_lines: list[str],
    rows: list[str],
    page: int,
    pages: int,
    total: int,
    empty_text: str,
) -> str:
    lines = [title, ""]
    lines.extend(intro_lines)
    if total == 0:
        lines.extend(["", empty_text])
        return "\n".join(lines)
    lines.append(f"Страница {int(page) + 1} из {int(pages)}")
    lines.append("")
    lines.extend(rows)
    return "\n".join(lines)


def report_keyboard() -> InlineKeyboardMarkup:
    return kb(
        [
            btn("💰 В меню", callback_data=MENU_CB, style="primary"),
            btn("✖️ Закрыть", callback_data=CLOSE_CB),
        ]
    )


def chunk_lines(
    lines: list[str], *, limit: int = MAX_MESSAGE_CHARS
) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in lines:
        text = str(line)
        pieces = (
            [text]
            if len(text) <= limit
            else [text[i : i + limit] for i in range(0, len(text), limit)]
        )
        for piece in pieces:
            addition = len(piece) + (1 if current else 0)
            if current and current_len + addition > limit:
                chunks.append("\n".join(current))
                current = []
                current_len = 0
                addition = len(piece)
            current.append(piece)
            current_len += addition
    if current:
        chunks.append("\n".join(current))
    return chunks or [""]


def format_money(value: Money | Decimal, currency: Optional[Currency] = None) -> str:
    if isinstance(value, Money):
        return format_money_amount(value.amount, value.currency)
    if currency is not None:
        return format_money_amount(value, currency)
    return format_decimal_plain(value)
