from __future__ import annotations

import asyncio
import logging

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from core.constants import SettingKey
from core.services import SettingsService

_LOG = logging.getLogger("tracks.admin")


def register_admin_handlers(
    router: Router,
    *,
    settings: SettingsService,
    admin_id: int,
    fallback_max_tracks: int,
) -> None:
    @router.message(
        Command("tracks_limit"), F.chat.type == ChatType.PRIVATE
    )
    async def tracks_limit(message: Message, state: FSMContext) -> None:
        if not message.from_user or message.from_user.id != admin_id:
            return
        await state.clear()
        if not message.text:
            return

        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            raw = await asyncio.to_thread(
                settings.get, SettingKey.MAX_TRACKS_PER_USER.value, ""
            )
            if raw == "0":
                cur = "без ограничений"
            elif raw:
                cur = raw
            else:
                cur = str(fallback_max_tracks)
            await message.answer(
                "Использование: /tracks_limit &lt;число&gt;\n"
                "0 — без ограничений на пользователя\n\n"
                f"Текущее значение: {cur}"
            )
            return

        raw = parts[1].strip()
        try:
            n = int(raw)
        except Exception:
            await message.answer("Не понял число. Пример: /tracks_limit 5")
            return
        if n < 0:
            await message.answer("Значение не может быть отрицательным.")
            return

        await asyncio.to_thread(
            settings.set_max_tracks_per_user, n
        )
        if n == 0:
            await message.answer(
                "Готово. Теперь лимита треков на пользователя нет."
            )
        else:
            await message.answer(
                f"Готово. Лимит треков на пользователя: {n}"
            )
        _LOG.info(
            "Tracks limit set to %s by admin_id=%s", n, admin_id
        )
