from __future__ import annotations

import asyncio
import logging
from typing import Optional

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from bot.routers.admin.guards import is_admin_message
from core.services import BlacklistService, UserService

logger = logging.getLogger("admin.blacklist")


def register_blacklist_handlers(
    router: Router,
    *,
    users: UserService,
    blacklist: Optional[BlacklistService],
    admin_id: int,
) -> None:
    @router.message(Command("blacklist_add"))
    async def blacklist_add(message: Message) -> None:
        if not is_admin_message(message, admin_id):
            return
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
            f"Добавлено в чёрный список: {tag}. "
            f"Обновлено записей пользователей: {updated}"
        )

    @router.message(Command("blacklist_remove"))
    async def blacklist_remove(message: Message) -> None:
        if not is_admin_message(message, admin_id):
            return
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
        await message.reply(f"Удалён из чёрного списка: {tag}")

    @router.message(Command("blacklist_list"))
    async def blacklist_list(message: Message) -> None:
        if not is_admin_message(message, admin_id):
            return
        if blacklist is None:
            await message.reply("Репозиторий чёрного списка не доступен.")
            return
        items = await asyncio.to_thread(blacklist.list)
        if not items:
            await message.reply("Чёрный список пуст.")
            return
        lines = [f"@{t} - {n or ''} (added {c})" for t, n, c in items]
        logger.info("Blacklist listed: %s items", len(items))
        await message.reply("\n".join(lines))
