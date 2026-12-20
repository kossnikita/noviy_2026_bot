from __future__ import annotations

import asyncio
import logging

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import Message

from bot.routers.admin.guards import is_admin_message
from bot.routers.admin.keyboards import build_admin_menu_keyboard
from core.services import ChatService, UserService

logger = logging.getLogger("admin")


def register_panel_handlers(
    router: Router,
    *,
    users: UserService,
    chats: ChatService,
    admin_id: int,
) -> None:
    @router.message(Command("admin"))
    async def admin_panel(message: Message) -> None:
        if not is_admin_message(message, admin_id):
            return
        user_count = await asyncio.to_thread(users.count)
        group_count = await asyncio.to_thread(chats.count)
        logger.info(
            "Admin opened panel: users=%s groups=%s",
            user_count,
            group_count,
        )
        await message.answer(
            f"Админ панель\nПользователей: {user_count}\nГрупп: {group_count}",
            reply_markup=build_admin_menu_keyboard(),
        )

    @router.message(
        Command("announce"),
        F.chat.type.in_(
            {ChatType.PRIVATE, ChatType.GROUP, ChatType.SUPERGROUP}
        ),
    )
    async def announce(message: Message) -> None:
        if not is_admin_message(message, admin_id):
            return
        if not message.text or message.bot is None:
            return
        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            await message.reply("Использование: /announce текст")
            return
        text = parts[1]
        sent = 0
        chat_ids = await asyncio.to_thread(chats.group_chat_ids)
        for chat_id in chat_ids:
            try:
                await message.bot.send_message(chat_id, text)
                sent += 1
            except Exception:
                pass
        logger.info("Announce sent to %s chats", sent)
        await message.reply(f"Отправлено в {sent} чатов.")
