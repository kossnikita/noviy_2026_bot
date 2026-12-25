from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.types import BotCommand
from aiogram.types.bot_command_scope_all_group_chats import (
    BotCommandScopeAllGroupChats,
)
from aiogram.types.bot_command_scope_all_private_chats import (
    BotCommandScopeAllPrivateChats,
)
from aiogram.types.bot_command_scope_chat import BotCommandScopeChat

logger = logging.getLogger("bot.commands")

USER_COMMANDS = (
    ("start", "Запуск и меню"),
    ("menu", "Показать меню"),
    ("help", "Что умеет бот"),
    ("track", "Добавить трек в список"),
    ("mytracks", "Мои добавленные треки"),
)

ADMIN_COMMANDS = (
    ("admin", "Админ-панель"),
    ("payments", "Оплаты гостей"),
    ("announce", "Объявление в группы"),
    ("tracks_close", "Закрыть изменения треков"),
    ("tracks_limit", "Лимит треков на пользователя"),
    ("tracks_list", "Список треков с временем и автором"),
    ("blacklist_add", "ЧС: добавить тег"),
    ("blacklist_remove", "ЧС: удалить тег"),
    ("blacklist_list", "ЧС: список"),
    ("toggle_new_users", "Вкл/выкл приём новых"),
    ("del", "Удалить файл (ответом на сообщение)"),
    ("ban", "Забанить автора"),
    ("unban", "Разбанить автора"),
    ("black", "Чёрный экран"),
    ("pause", "Пауза смены сцен"),
    ("go", "Снять паузу"),
    ("next", "Следующая сцена"),
    ("phase", "Фаза ночи"),
    ("chat", "Показ медиа из чата"),
    ("status", "Статус экрана"),
)

GROUP_COMMANDS = (
    ("boom", "Взрыв частиц"),
    ("snow", "Метель"),
    ("salute", "Салют"),
    ("face", "Лицо на дроп (ответом на сообщение)"),
    ("heads", "Головы человека"),
)


def _to_commands(pairs) -> list[BotCommand]:
    return [
        BotCommand(command=command, description=description)
        for command, description in pairs
    ]


async def configure_bot_commands(bot: Bot, admin_id: int) -> None:
    user_commands = _to_commands(USER_COMMANDS)
    admin_commands = _to_commands(USER_COMMANDS + ADMIN_COMMANDS)
    try:
        await bot.set_my_commands(
            user_commands, scope=BotCommandScopeAllPrivateChats()
        )
        logger.info(
            "Registered menu commands for private chats: %s",
            ", ".join(f"/{c.command}" for c in user_commands),
        )
        await bot.set_my_commands(
            admin_commands, scope=BotCommandScopeChat(chat_id=admin_id)
        )
        logger.info(
            "Registered menu commands for admin chat: %s",
            ", ".join(f"/{c.command}" for c in admin_commands),
        )
        group_commands = _to_commands(GROUP_COMMANDS)
        await bot.set_my_commands(
            group_commands, scope=BotCommandScopeAllGroupChats()
        )
        logger.info(
            "Registered menu commands for group chats: %s",
            ", ".join(f"/{c.command}" for c in group_commands),
        )
    except Exception as e:
        logger.warning("Failed to set bot commands: %s", e)
