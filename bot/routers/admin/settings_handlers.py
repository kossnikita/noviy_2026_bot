from __future__ import annotations

import asyncio
import logging
from typing import Optional

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from bot.routers.admin.guards import is_admin_message
from core.services import SettingsService

logger = logging.getLogger("admin.settings")


def register_settings_handlers(
    router: Router,
    *,
    settings: Optional[SettingsService],
    admin_id: int,
) -> None:
    @router.message(Command("toggle_new_users"))
    async def toggle_new_users(message: Message) -> None:
        if not is_admin_message(message, admin_id):
            return
        if settings is None:
            await message.reply("Репозиторий настроек недоступен.")
            return
        new_value = await asyncio.to_thread(settings.toggle_new_users)
        logger.info("Toggled allow_new_users to %s", new_value)
        await message.reply(
            "Автодобавление новых пользователей теперь: "
            f"{'включено' if new_value == '1' else 'выключено'}"
        )
