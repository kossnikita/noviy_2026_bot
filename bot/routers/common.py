from __future__ import annotations

import asyncio
import logging

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.state import default_state
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.plugins.loader import registry
from core.services import BlacklistService, SettingsService, UserService

logger = logging.getLogger("common")


def build_user_menu_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text=text, callback_data=cb)]
        for text, cb in registry.user_menu_entries()
    ]
    if not buttons:
        buttons = [
            [
                InlineKeyboardButton(
                    text="Пока что пусто...", callback_data="noop"
                )
            ]
        ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def setup_common_router(
    user_repo: UserService,
    admin_id: int,
    settings_repo: SettingsService,
    blacklist_repo: BlacklistService,
) -> Router:
    router = Router(name="common")

    async def _notify_admin(bot, text: str) -> None:
        try:
            await bot.send_message(admin_id, text)
        except Exception:
            pass

    async def _touch(user_id: int) -> None:
        try:
            await asyncio.to_thread(user_repo.touch_activity, user_id)
        except Exception:
            pass

    @router.message(CommandStart(), F.chat.type == ChatType.PRIVATE)
    async def on_start(message: Message):
        u = message.from_user
        if u is None:
            return

        bot = message.bot
        if bot is None:
            return

        try:
            result = await asyncio.to_thread(
                user_repo.register_user,
                u.id,
                u.username,
                u.first_name,
                u.last_name,
            )
        except Exception:
            logger.exception("Failed to register user id=%s", u.id)
            await message.answer(
                "Временная ошибка. Попробуйте позже ещё раз."
            )
            return

        full = (u.first_name or "") + (
            " " + u.last_name if u.last_name else ""
        )

        if result == "blacklisted":
            await _notify_admin(
                bot,
                f"Черный список: пользователь @{u.username} ({u.id}) "
                "попытался подключиться.",
            )
            await message.answer("Вам отказано: вы в чёрном списке.")
            logger.info(
                "Blocked blacklisted user: id=%s username=%s",
                u.id,
                u.username,
            )
            return

        if result == "closed":
            await _notify_admin(
                bot,
                "Новый пользователь попытался подключиться "
                "(автодобавление отключено): "
                f"@{u.username} ({u.id}) {full}",
            )
            await message.answer(
                "Регистрация новых пользователей временно отключена."
            )
            logger.info(
                "New user rejected (auto-add disabled): id=%s username=%s",
                u.id,
                u.username,
            )
            return

        if result == "registered":
            await _notify_admin(
                bot, f"Новый пользователь: @{u.username} ({u.id}) {full}"
            )
            logger.info(
                "New user registered: id=%s username=%s", u.id, u.username
            )
        else:
            logger.debug(
                "Existing user started bot: id=%s username=%s",
                u.id,
                u.username,
            )

        await message.answer("Добро пожаловать!")
        logger.debug("Sent welcome to user_id=%s", u.id)

    @router.message(Command("menu"), F.chat.type == ChatType.PRIVATE)
    async def menu(message: Message):
        if message.from_user:
            await _touch(message.from_user.id)
        await message.answer(
            "Тут пока пусто.",
            reply_markup=build_user_menu_keyboard(),
        )
        logger.debug(
            "Menu requested by user_id=%s",
            getattr(message.from_user, "id", None),
        )

    @router.callback_query(F.data == "noop")
    async def noop_cb(cb: CallbackQuery):
        if cb.from_user:
            await _touch(cb.from_user.id)
        await cb.answer("Но наверное что-то будет", show_alert=False)
        logger.debug(
            "No-op callback by user_id=%s", getattr(cb.from_user, "id", None)
        )

    @router.message(
        StateFilter(default_state),
        F.chat.type == ChatType.PRIVATE,
        F.text,
        ~F.text.startswith("/"),
    )
    async def fallback_text(message: Message):
        await message.answer(
            "Не понял сообщение.\n\n" "Команды: /menu, /track, /mytracks"
        )
        logger.debug(
            "Fallback text reply to user_id=%s",
            getattr(message.from_user, "id", None),
        )

    @router.message(
        StateFilter(default_state), F.chat.type == ChatType.PRIVATE, ~F.text
    )
    async def fallback_other(message: Message):
        await message.answer("Я понимаю команды. Откройте меню: /menu")
        logger.debug(
            "Fallback non-text reply to user_id=%s",
            getattr(message.from_user, "id", None),
        )

    return router
