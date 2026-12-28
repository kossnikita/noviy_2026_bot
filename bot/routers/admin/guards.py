from __future__ import annotations

import asyncio
import logging

from aiogram.types import CallbackQuery, Message

from core.services import UserService

logger = logging.getLogger("admin.guards")


async def _check_admin(user_id: int, users: UserService) -> bool:
    try:
        return await asyncio.to_thread(users.is_admin, int(user_id))
    except Exception:
        logger.exception("Failed to check admin flag user_id=%s", user_id)
        return False


async def is_admin_message(message: Message, users: UserService) -> bool:
    if message.from_user is None:
        return False
    return await _check_admin(int(message.from_user.id), users)


async def is_admin_callback(cb: CallbackQuery, users: UserService) -> bool:
    if cb.from_user is None:
        return False
    return await _check_admin(int(cb.from_user.id), users)
