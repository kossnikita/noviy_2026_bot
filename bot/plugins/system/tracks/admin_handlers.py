from __future__ import annotations

import asyncio
import logging

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from bot.plugins.system.tracks.access import (
    get_tracks_close_ts,
    max_tracks_per_user,
)
from bot.plugins.system.tracks.ui import (
    TRACKS_ADMIN_CB,
    closed_text,
)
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
    async def tracks_limit(message: Message) -> None:
        if not message.from_user or message.from_user.id != admin_id:
            return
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

    @router.callback_query(F.data == TRACKS_ADMIN_CB)
    async def admin_tracks(cb: CallbackQuery) -> None:
        await cb.answer()
        close_ts = await get_tracks_close_ts(settings)
        max_tracks = await max_tracks_per_user(settings, fallback_max_tracks)
        if close_ts is None:
            status = "Закрытие списка треков: не задано"
        else:
            status = closed_text(close_ts)
        if cb.message:
            limit_text = (
                "без ограничений" if max_tracks == 0 else str(max_tracks)
            )
            await cb.message.answer(
                "Треки:\n"
                f"{status}\n\n"
                f"Лимит треков на пользователя: {limit_text}\n\n"
                "Команды:\n"
                "- /tracks_close &lt;время&gt; (UTC) — задать закрытие\n"
                "- /tracks_limit &lt;число&gt; — лимит (0 = без ограничений)\n"
                "- /mytracks — ваши треки\n"
                "- /track — добавить трек"
            )
