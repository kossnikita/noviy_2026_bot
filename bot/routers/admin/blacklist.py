from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.routers.admin.dashboard import (
    AdminDeps,
    edit_or_send_card,
    load_dashboard_state,
    dashboard_text,
    dashboard_keyboard,
)
from bot.routers.admin.guards import is_admin_callback, is_admin_message
from bot.routers.admin.keyboards import (
    ADMIN_BLACKLIST_CB,
    ADMIN_BL_ASK_PREFIX,
    ADMIN_BL_DELOK_PREFIX,
    ADMIN_MENU_CB,
)
from bot.ui import Card, btn, esc, kb, local_time_html, safe_answer

logger = logging.getLogger("admin.blacklist")


def _dt_ts(value: datetime) -> int:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return int(value.timestamp())


def register_blacklist_handlers(
    router: Router, *, deps: AdminDeps
) -> None:
    users = deps.users
    blacklist = deps.blacklist

    async def _list_payload() -> tuple[str, object]:
        if blacklist is None:
            return "Репозиторий чёрного списка недоступен.", kb(
                [btn("⬅️ В админ-панель", callback_data=ADMIN_MENU_CB)]
            )
        entries = await asyncio.to_thread(
            blacklist.list_entries, 20, 0
        )
        if not entries:
            return (
                "📋 <b>Чёрный список</b>\n\nСписок пуст.",
                kb([btn("⬅️ В админ-панель", callback_data=ADMIN_MENU_CB)]),
            )
        lines = ["📋 <b>Чёрный список</b>", ""]
        rows = []
        for entry in entries:
            tag = str(entry.tag)
            note = getattr(entry, "note", None)
            created_at = getattr(entry, "created_at", None)
            line = f"• <b>@{esc(tag)}</b>"
            if note:
                line += f" — {esc(note)}"
            if created_at is not None:
                line += f" · {local_time_html(_dt_ts(created_at))}"
            lines.append(line)
            rows.append(
                [
                    btn(
                        f"🗑 Удалить @{tag}",
                        callback_data=f"{ADMIN_BL_ASK_PREFIX}{tag}",
                        style="danger",
                    )
                ]
            )
        rows.append(
            [btn("⬅️ В админ-панель", callback_data=ADMIN_MENU_CB)]
        )
        return "\n".join(lines), kb(*rows)

    @router.message(Command("blacklist_add"), F.chat.type == ChatType.PRIVATE)
    async def blacklist_add(message: Message, state: FSMContext) -> None:
        if not is_admin_message(message, deps.admin_id):
            return
        await state.clear()
        if not message.text:
            return
        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            await message.reply(
                "Использование: /blacklist_add @username [примечание]"
            )
            return
        args = parts[1].split(maxsplit=1)
        tag = args[0]
        note = args[1] if len(args) > 1 else None
        if blacklist is not None:
            updated = await asyncio.to_thread(
                blacklist.add_with_user_mark, tag, note
            )
        else:
            updated = await asyncio.to_thread(
                users.blacklist_by_username, tag
            )
        logger.info("Blacklist add tag=%s updated_users=%s", tag, updated)
        await message.reply(
            f"Добавлено в чёрный список: {esc(tag)}. "
            f"Обновлено записей пользователей: {updated}"
        )

    @router.message(
        Command("blacklist_remove"), F.chat.type == ChatType.PRIVATE
    )
    async def blacklist_remove(message: Message, state: FSMContext) -> None:
        if not is_admin_message(message, deps.admin_id):
            return
        await state.clear()
        if not message.text:
            return
        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            await message.reply("Использование: /blacklist_remove @username")
            return
        tag = parts[1].strip()
        if blacklist is not None:
            await asyncio.to_thread(blacklist.remove, tag)
        logger.info("Blacklist removed tag=%s", tag)
        await message.reply(f"Удалён из чёрного списка: {esc(tag)}")

    @router.message(Command("blacklist_list"), F.chat.type == ChatType.PRIVATE)
    async def blacklist_list(message: Message, state: FSMContext) -> None:
        if not is_admin_message(message, deps.admin_id):
            return
        await state.clear()
        if blacklist is None:
            await message.reply("Репозиторий чёрного списка недоступен.")
            return
        items = await asyncio.to_thread(blacklist.list)
        if not items:
            await message.reply("Чёрный список пуст.")
            return
        lines = []
        for tag, note, created_at in items:
            line = f"• <b>@{esc(tag)}</b>"
            if note:
                line += f" — {esc(note)}"
            line += f" · добавлен {local_time_html(_dt_ts(created_at))}"
            lines.append(line)
        logger.info("Blacklist listed: %s items", len(items))

        chunks: list[str] = []
        current: list[str] = []
        current_len = 0
        for line in lines:
            if current and current_len + len(line) + 1 > 3500:
                chunks.append("\n".join(current))
                current = []
                current_len = 0
            current.append(line)
            current_len += len(line) + 1
        if current:
            chunks.append("\n".join(current))
        for chunk in chunks:
            await message.reply(chunk)

    @router.callback_query(F.data == ADMIN_BLACKLIST_CB)
    async def blacklist_cb(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not is_admin_callback(cb, deps.admin_id):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        await state.clear()
        text, keyboard = await _list_payload()
        if cb.message:
            card = Card.from_message(bot, cb.message)
            await edit_or_send_card(
                bot,
                int(cb.message.chat.id),
                card,
                text,
                reply_markup=keyboard,
            )
        await safe_answer(cb)

    @router.callback_query(F.data.startswith(ADMIN_BL_ASK_PREFIX))
    async def blacklist_delete_ask(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not is_admin_callback(cb, deps.admin_id):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if blacklist is None or cb.message is None:
            await safe_answer(
                cb, "Репозиторий чёрного списка недоступен.", show_alert=True
            )
            return
        await state.clear()
        tag = (cb.data or "")[len(ADMIN_BL_ASK_PREFIX) :]
        entry = await asyncio.to_thread(blacklist.get, tag)
        card = Card.from_message(bot, cb.message)
        if entry is None:
            await safe_answer(cb, "Запись уже удалена", show_alert=True)
            text, keyboard = await _list_payload()
            await edit_or_send_card(
                bot,
                int(cb.message.chat.id),
                card,
                text,
                reply_markup=keyboard,
            )
            return
        note = getattr(entry, "note", None)
        text = f"Удалить из чёрного списка?\n\n<b>@{esc(entry.tag)}</b>"
        if note:
            text += f"\n{esc(note)}"
        await card.edit(
            text,
            reply_markup=kb(
                [
                    btn(
                        "🗑 Удалить",
                        callback_data=(
                            f"{ADMIN_BL_DELOK_PREFIX}{entry.tag}"
                        ),
                        style="danger",
                    ),
                    btn(
                        "↩️ Назад",
                        callback_data=ADMIN_BLACKLIST_CB,
                        style="primary",
                    ),
                ]
            ),
        )
        await safe_answer(cb)

    @router.callback_query(F.data.startswith(ADMIN_BL_DELOK_PREFIX))
    async def blacklist_delete_confirm(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not is_admin_callback(cb, deps.admin_id):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if blacklist is None:
            await safe_answer(
                cb, "Репозиторий чёрного списка недоступен.", show_alert=True
            )
            return
        await state.clear()
        tag = (cb.data or "")[len(ADMIN_BL_DELOK_PREFIX) :]
        await asyncio.to_thread(blacklist.remove, tag)
        logger.info("Blacklist removed via panel tag=%s", tag)
        text, keyboard = await _list_payload()
        if cb.message:
            card = Card.from_message(bot, cb.message)
            await edit_or_send_card(
                bot,
                int(cb.message.chat.id),
                card,
                text,
                reply_markup=keyboard,
            )
        await safe_answer(cb, "Удалён из чёрного списка")
