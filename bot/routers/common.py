from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.state import default_state
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    Message,
)

from bot.commands import (
    ADMIN_COMMANDS,
    USER_COMMANDS,
    sync_chat_commands,
)
from bot.plugins.loader import registry
from bot.ui import Card, btn, esc, kb, safe_answer, send_card
from core.services import BlacklistService, SettingsService, UserService

logger = logging.getLogger("common")

START_ADD_CB = "tracks:menu"
START_MY_CB = "tracks:my"
MENU_OPEN_CB = "menu:open"


def _menu_entries(include_admin: bool) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    seen: set[str] = set()
    for entry in registry.user_menu_entries():
        if not entry:
            continue
        text, cb = entry
        if not text or not cb or cb in seen:
            continue
        seen.add(cb)
        entries.append((text, cb))
    if include_admin:
        entries.append(("🛠 Админ-панель", "admin:menu"))
    return entries


def build_user_menu_keyboard(
    *, include_admin: bool = False
) -> InlineKeyboardMarkup | None:
    rows = [
        [btn(text, callback_data=cb)]
        for text, cb in _menu_entries(include_admin)
    ]
    if not rows:
        return None
    return kb(*rows)


def build_start_keyboard(
    *, include_admin: bool = False
) -> InlineKeyboardMarkup:
    rows = [
        [
            btn(
                "🎵 Добавить трек",
                callback_data=START_ADD_CB,
                style="primary",
            ),
            btn("📋 Мои треки", callback_data=START_MY_CB),
        ]
    ]
    for text, cb in _menu_entries(include_admin=False):
        if cb == START_ADD_CB:
            continue
        rows.append([btn(text, callback_data=cb)])
    if include_admin:
        rows.append([btn("🛠 Админ-панель", callback_data="admin:menu")])
    return kb(*rows)


def _help_text(*, include_admin: bool) -> str:
    lines = [
        "<b>Что умеет бот</b>",
        "",
        "Треки заказываются только в личном чате с ботом.",
        "",
    ]
    for command, description in USER_COMMANDS:
        lines.append(f"/{command} — {esc(description)}")
    if include_admin:
        lines.extend(["", "<b>Команды администратора</b>"])
        for command, description in ADMIN_COMMANDS:
            lines.append(f"/{command} — {esc(description)}")
    return "\n".join(lines)


def setup_common_router(
    user_repo: UserService,
    bootstrap_admin_id: int,
    settings_repo: SettingsService,
    blacklist_repo: BlacklistService,
) -> Router:
    router = Router(name="common")

    async def _admin_ids() -> list[int]:
        try:
            return await asyncio.to_thread(user_repo.list_admin_ids)
        except Exception:
            logger.exception("Failed to load admin ids")
            return []

    async def _is_admin(user_id: int) -> bool:
        try:
            return await asyncio.to_thread(user_repo.is_admin, int(user_id))
        except Exception:
            logger.exception("Failed to check admin flag user_id=%s", user_id)
            return False

    async def _notify_admins(
        bot: Bot, text: str, *, exclude_user_id: int | None = None
    ) -> None:
        for admin_id in await _admin_ids():
            if exclude_user_id is not None and admin_id == int(exclude_user_id):
                continue
            try:
                await bot.send_message(admin_id, text)
            except Exception:
                logger.debug(
                    "Failed to notify admin_id=%s", admin_id, exc_info=True
                )

    async def _touch(user_id: int) -> None:
        try:
            await asyncio.to_thread(user_repo.touch_activity, user_id)
        except Exception:
            pass

    def _user_tag(user) -> str:
        if getattr(user, "username", None):
            return f"@{esc(user.username)}"
        return esc(str(user.id))

    def _menu_payload(include_admin: bool) -> tuple[str, InlineKeyboardMarkup | None]:
        keyboard = build_user_menu_keyboard(include_admin=include_admin)
        if keyboard is None:
            return "Сейчас доступных разделов нет.", None
        return "Выберите действие:", keyboard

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
                is_admin=(int(u.id) == int(bootstrap_admin_id)),
            )
        except Exception:
            logger.exception("Failed to register user id=%s", u.id)
            await message.answer(
                "Временная ошибка. Попробуйте позже ещё раз."
            )
            return

        full = ((u.first_name or "") + (
            " " + u.last_name if u.last_name else ""
        )).strip()

        if result == "blacklisted":
            await _notify_admins(
                bot,
                f"Черный список: пользователь {_user_tag(u)} ({u.id}) "
                "попытался подключиться.",
                exclude_user_id=int(u.id),
            )
            await message.answer("Вам отказано: вы в чёрном списке.")
            logger.info(
                "Blocked blacklisted user: id=%s username=%s",
                u.id,
                u.username,
            )
            return

        if result == "closed":
            await _notify_admins(
                bot,
                "Новый пользователь попытался подключиться "
                "(автодобавление отключено): "
                f"{_user_tag(u)} ({u.id}) {esc(full)}",
                exclude_user_id=int(u.id),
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
            await _notify_admins(
                bot,
                f"Новый пользователь: {_user_tag(u)} ({u.id}) {esc(full)}",
                exclude_user_id=int(u.id),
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

        is_admin = await _is_admin(int(u.id))
        await sync_chat_commands(bot, int(u.id), is_admin)
        text = (
            "Добро пожаловать!\n\n"
            "Здесь можно заказать треки на вечеринку, следить за своими "
            "заявками и участвовать в конкурсах.\n\n"
            "Треки заказываются в этом личном чате.\n"
            "/track — добавить трек\n"
            "/mytracks — ваши треки\n"
            "/help — все команды"
        )
        await message.answer(
            text, reply_markup=build_start_keyboard(include_admin=is_admin)
        )
        logger.debug("Sent welcome to user_id=%s", u.id)

    @router.message(Command("help"), F.chat.type == ChatType.PRIVATE)
    async def help_command(message: Message):
        if message.from_user:
            await _touch(message.from_user.id)
        is_admin = bool(
            message.from_user and await _is_admin(int(message.from_user.id))
        )
        await message.answer(_help_text(include_admin=is_admin))

    @router.message(Command("menu"), F.chat.type == ChatType.PRIVATE)
    async def menu(message: Message):
        if message.from_user:
            await _touch(message.from_user.id)
        is_admin = bool(
            message.from_user and await _is_admin(int(message.from_user.id))
        )
        if is_admin and message.bot is not None:
            await sync_chat_commands(message.bot, int(message.from_user.id), True)
        text, keyboard = _menu_payload(is_admin)
        await message.answer(text, reply_markup=keyboard)
        logger.debug(
            "Menu requested by user_id=%s",
            getattr(message.from_user, "id", None),
        )

    @router.callback_query(F.data.in_({MENU_OPEN_CB, "noop"}))
    async def menu_open(cb: CallbackQuery, bot: Bot):
        if cb.from_user:
            await _touch(cb.from_user.id)
        is_admin = bool(cb.from_user and await _is_admin(int(cb.from_user.id)))
        if cb.from_user:
            await sync_chat_commands(bot, int(cb.from_user.id), is_admin)
        text, keyboard = _menu_payload(is_admin)
        if cb.message:
            card = Card.from_message(bot, cb.message)
            if not await card.edit(text, reply_markup=keyboard):
                await send_card(
                    bot,
                    cb.message.chat.id,
                    text,
                    reply_markup=keyboard,
                )
        await safe_answer(cb)

    @router.message(
        StateFilter(default_state),
        F.chat.type == ChatType.PRIVATE,
        F.text,
        ~F.text.startswith("/"),
    )
    async def fallback_text(message: Message):
        await message.answer(
            "Не понял сообщение.\n"
            "Нажмите «Меню» или отправьте /help.",
            reply_markup=kb(
                [btn("Меню", callback_data=MENU_OPEN_CB, style="primary")]
            ),
        )
        logger.debug(
            "Fallback text reply to user_id=%s",
            getattr(message.from_user, "id", None),
        )

    @router.message(
        StateFilter(default_state), F.chat.type == ChatType.PRIVATE, ~F.text
    )
    async def fallback_other(message: Message):
        await message.answer(
            "Я понимаю команды и текст. Откройте меню: /menu",
            reply_markup=kb(
                [btn("Меню", callback_data=MENU_OPEN_CB, style="primary")]
            ),
        )
        logger.debug(
            "Fallback non-text reply to user_id=%s",
            getattr(message.from_user, "id", None),
        )

    return router
