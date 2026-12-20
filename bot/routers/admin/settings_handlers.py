from __future__ import annotations

import asyncio
import logging

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.routers.admin.dashboard import AdminDeps
from bot.routers.admin.guards import is_admin_message

logger = logging.getLogger("admin.settings")


def register_settings_handlers(router: Router, *, deps: AdminDeps) -> None:
    settings = deps.settings

    @router.message(
        Command("toggle_new_users"), F.chat.type == ChatType.PRIVATE
    )
    async def toggle_new_users(
        message: Message, state: FSMContext
    ) -> None:
        if not is_admin_message(message, deps.admin_id):
            return
        await state.clear()
        if settings is None:
            await message.reply("Репозиторий настроек недоступен.")
            return
        new_value = await asyncio.to_thread(settings.toggle_new_users)
        logger.info("Toggled allow_new_users to %s", new_value)
        await message.reply(
            "Автодобавление новых пользователей теперь: "
            f"{'включено' if new_value == '1' else 'выключено'}"
        )
