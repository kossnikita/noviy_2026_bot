from __future__ import annotations

from aiogram.types import CallbackQuery, Message


def is_admin_message(message: Message, admin_id: int) -> bool:
    return bool(message.from_user and message.from_user.id == admin_id)


def is_admin_callback(cb: CallbackQuery, admin_id: int) -> bool:
    return bool(cb.from_user and cb.from_user.id == admin_id)
