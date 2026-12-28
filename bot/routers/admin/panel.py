from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.enums import ChatType, ParseMode
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardMarkup, CallbackQuery, Message

from bot.routers.admin.dashboard import (
    AdminDeps,
    card_from_data,
    card_payload,
    dashboard_keyboard,
    dashboard_text,
    edit_or_send_card,
    load_dashboard_state,
)
from bot.routers.admin.guards import is_admin_callback, is_admin_message
from bot.routers.admin.keyboards import (
    ADMIN_ANNOUNCE_CANCEL_CB,
    ADMIN_ANNOUNCE_CB,
    ADMIN_ANNOUNCE_CONFIRM_CB,
    ADMIN_ANNOUNCE_RETRY_CB,
    ADMIN_MENU_CB,
    ADMIN_REFRESH_CB,
    ADMIN_TOGGLE_GUEST_FEATURES_CB,
    ADMIN_TOGGLE_MEDIA_CB,
    ADMIN_TOGGLE_USERS_CB,
)
from bot.routers.admin.states import AdminStates
from bot.ui import Card, btn, esc, kb, safe_answer, send_card

logger = logging.getLogger("admin")


def register_panel_handlers(router: Router, *, deps: AdminDeps) -> None:
    async def _dashboard_payload() -> tuple[str, InlineKeyboardMarkup]:
        state = await load_dashboard_state(deps)
        return dashboard_text(state), dashboard_keyboard(
            deps.mini_app_url
        )

    async def _edit_dashboard(
        cb: CallbackQuery,
        bot: Bot,
        *,
        answer_text: str | None = None,
    ) -> None:
        text, keyboard = await _dashboard_payload()
        if cb.message:
            card = Card.from_message(bot, cb.message)
            await edit_or_send_card(
                bot,
                int(cb.message.chat.id),
                card,
                text,
                reply_markup=keyboard,
            )
        await safe_answer(cb, answer_text)

    @router.message(Command("admin"), F.chat.type == ChatType.PRIVATE)
    async def admin_panel(message: Message, state: FSMContext) -> None:
        if not await is_admin_message(message, deps.users):
            return
        await state.clear()
        dash = await load_dashboard_state(deps)
        logger.info(
            "Admin opened panel: users=%s groups=%s",
            dash["user_count"],
            dash["group_count"],
        )
        await message.answer(
            dashboard_text(dash),
            reply_markup=dashboard_keyboard(deps.mini_app_url),
        )

    @router.callback_query(F.data.in_({ADMIN_MENU_CB, ADMIN_REFRESH_CB}))
    async def dashboard_cb(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        await state.clear()
        await _edit_dashboard(
            cb,
            bot,
            answer_text="Обновлено" if cb.data == ADMIN_REFRESH_CB else None,
        )

    @router.callback_query(F.data == ADMIN_TOGGLE_USERS_CB)
    async def toggle_users_cb(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if deps.settings is None:
            await safe_answer(
                cb, "Репозиторий настроек недоступен.", show_alert=True
            )
            return
        await state.clear()
        new_value = await asyncio.to_thread(deps.settings.toggle_new_users)
        logger.info("Toggled allow_new_users to %s", new_value)
        await _edit_dashboard(
            cb,
            bot,
            answer_text=(
                "Приём новых включён"
                if new_value == "1"
                else "Приём новых выключен"
            ),
        )

    @router.callback_query(
        F.data.in_(
            {ADMIN_TOGGLE_GUEST_FEATURES_CB, ADMIN_TOGGLE_MEDIA_CB}
        )
    )
    async def toggle_guest_features_cb(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if deps.settings is None:
            await safe_answer(
                cb, "Репозиторий настроек недоступен.", show_alert=True
            )
            return
        await state.clear()
        new_value = await asyncio.to_thread(
            deps.settings.toggle_guest_features
        )
        logger.info("Toggled guest_features_enabled to %s", new_value)
        await _edit_dashboard(
            cb,
            bot,
            answer_text=(
                "Гостевые команды и медиа включены"
                if new_value == "1"
                else "Гостевые команды и медиа выключены"
            ),
        )

    @router.callback_query(F.data == ADMIN_ANNOUNCE_CB)
    async def announce_start_cb(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if cb.message is None:
            await safe_answer(cb)
            return
        await state.set_state(AdminStates.waiting_announce)
        card = Card.from_message(bot, cb.message)
        text = (
            "Отправьте сообщение для рассылки в группы: текст, фото, видео "
            "или пересланное сообщение.\n"
            "Перед отправкой покажу подтверждение."
        )
        await card.edit(
            text,
            reply_markup=kb(
                [
                    btn(
                        "❌ Отмена",
                        callback_data=ADMIN_ANNOUNCE_CANCEL_CB,
                        style="danger",
                    )
                ]
            ),
        )
        await state.update_data(card=card_payload(card))
        await safe_answer(cb)

    @router.message(AdminStates.waiting_announce, F.chat.type == ChatType.PRIVATE)
    async def announce_content(
        message: Message, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_message(message, deps.users):
            return
        if message.text and message.text.startswith("/"):
            await state.clear()
            raise SkipHandler

        data = await state.get_data()
        prompt_card = card_from_data(bot, data)
        if prompt_card is not None:
            await prompt_card.edit(
                "Сообщение получено. Подтвердите отправку ниже.",
                reply_markup=None,
            )
        confirm_card = await send_card(
            bot,
            int(message.chat.id),
            "Отправить это сообщение во все группы?",
            reply_markup=kb(
                [
                    btn(
                        "📤 Отправить",
                        callback_data=ADMIN_ANNOUNCE_CONFIRM_CB,
                        style="success",
                    ),
                    btn(
                        "❌ Отмена",
                        callback_data=ADMIN_ANNOUNCE_CANCEL_CB,
                        style="danger",
                    ),
                ]
            ),
        )
        await state.set_state(AdminStates.waiting_announce_confirm)
        await state.update_data(
            card=card_payload(confirm_card),
            announce_source={
                "chat_id": int(message.chat.id),
                "message_id": int(message.message_id),
            },
            announce_failed=[],
        )

    @router.callback_query(F.data == ADMIN_ANNOUNCE_CONFIRM_CB)
    async def announce_confirm(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        data = await state.get_data()
        source = data.get("announce_source")
        card = (
            Card.from_message(bot, cb.message) if cb.message else None
        )
        if not isinstance(source, dict):
            await safe_answer(
                cb, "Черновик устарел — начните рассылку заново", show_alert=True
            )
            return
        await safe_answer(cb, "Отправляю…")
        await state.clear()
        admin_chat_id = (
            int(cb.message.chat.id)
            if cb.message
            else int(cb.from_user.id) if cb.from_user else 0
        )
        chat_ids = await asyncio.to_thread(deps.chats.group_chat_ids)
        if card is not None:
            await card.edit(f"Отправляю в {len(chat_ids)} групп…")

        sent = 0
        failed_ids: list[int] = []
        for target_id in chat_ids:
            try:
                await bot.copy_message(
                    chat_id=int(target_id),
                    from_chat_id=int(source["chat_id"]),
                    message_id=int(source["message_id"]),
                )
                sent += 1
            except Exception as e:
                failed_ids.append(int(target_id))
                logger.warning(
                    "Announce delivery failed chat_id=%s: %s", target_id, e
                )

        await state.update_data(
            announce_failed=failed_ids,
            announce_source=source,
        )
        if not chat_ids:
            text = "В базе нет групп для рассылки."
        else:
            text = (
                "Рассылка завершена.\n"
                f"Отправлено: {sent}\n"
                f"Ошибок: {len(failed_ids)}"
            )
        rows = []
        if failed_ids:
            rows.append(
                [
                    btn(
                        f"🔁 Повторить для ошибочных ({len(failed_ids)})",
                        callback_data=ADMIN_ANNOUNCE_RETRY_CB,
                        style="primary",
                    )
                ]
            )
        rows.append(
            [btn("⬅️ В админ-панель", callback_data=ADMIN_MENU_CB)]
        )
        await edit_or_send_card(
            bot,
            admin_chat_id,
            card,
            text,
            reply_markup=kb(*rows),
        )
        logger.info("Announce sent to %s chats, failed=%s", sent, len(failed_ids))

    @router.callback_query(F.data == ADMIN_ANNOUNCE_RETRY_CB)
    async def announce_retry(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        data = await state.get_data()
        failed_ids = [int(x) for x in (data.get("announce_failed") or [])]
        source = data.get("announce_source")
        card = (
            Card.from_message(bot, cb.message) if cb.message else None
        )
        if not failed_ids or not isinstance(source, dict):
            await safe_answer(cb, "Нет ошибочных чатов для повтора")
            return
        await safe_answer(cb, "Повторяю…")
        if card is not None:
            await card.edit(f"Повторяю для {len(failed_ids)} групп…")

        sent = 0
        remaining: list[int] = []
        for target_id in failed_ids:
            try:
                await bot.copy_message(
                    chat_id=int(target_id),
                    from_chat_id=int(source["chat_id"]),
                    message_id=int(source["message_id"]),
                )
                sent += 1
            except Exception as e:
                remaining.append(int(target_id))
                logger.warning(
                    "Announce retry failed chat_id=%s: %s", target_id, e
                )
        await state.update_data(announce_failed=remaining)
        text = (
            "Повтор завершён.\n"
            f"Отправлено: {sent}\n"
            f"Ошибок: {len(remaining)}"
        )
        rows = []
        if remaining:
            rows.append(
                [
                    btn(
                        f"🔁 Повторить для ошибочных ({len(remaining)})",
                        callback_data=ADMIN_ANNOUNCE_RETRY_CB,
                        style="primary",
                    )
                ]
            )
        rows.append(
            [btn("⬅️ В админ-панель", callback_data=ADMIN_MENU_CB)]
        )
        admin_chat_id = (
            int(cb.message.chat.id)
            if cb.message
            else int(cb.from_user.id) if cb.from_user else 0
        )
        await edit_or_send_card(
            bot,
            admin_chat_id,
            card,
            text,
            reply_markup=kb(*rows),
        )

    @router.callback_query(F.data == ADMIN_ANNOUNCE_CANCEL_CB)
    async def announce_cancel(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        await state.clear()
        text, keyboard = await _dashboard_payload()
        if cb.message:
            card = Card.from_message(bot, cb.message)
            await edit_or_send_card(
                bot,
                int(cb.message.chat.id),
                card,
                text,
                reply_markup=keyboard,
            )
        await safe_answer(cb, "Отменено")

    @router.message(
        Command("announce"),
        F.chat.type.in_(
            {ChatType.PRIVATE, ChatType.GROUP, ChatType.SUPERGROUP}
        ),
    )
    async def announce(message: Message, state: FSMContext, bot: Bot) -> None:
        if not await is_admin_message(message, deps.users):
            return
        await state.clear()
        if not message.text:
            return
        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            await message.reply(
                "Использование: /announce текст\n"
                "Для рассылки с медиа откройте /admin → «Рассылка»."
            )
            return
        text = esc(parts[1])
        sent = 0
        failed = 0
        chat_ids = await asyncio.to_thread(deps.chats.group_chat_ids)
        for chat_id in chat_ids:
            try:
                await bot.send_message(
                    int(chat_id), text, parse_mode=ParseMode.HTML
                )
                sent += 1
            except Exception:
                failed += 1
        logger.info("Announce sent to %s chats, failed=%s", sent, failed)
        await message.reply(
            f"Отправлено в {sent} чатов. Ошибок: {failed}."
        )
