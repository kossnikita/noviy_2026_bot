from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Optional

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from bot.routers.admin.guards import is_admin_callback, is_admin_message
from bot.routers.admin.keyboards import tracks_close_confirm_kb
from bot.routers.admin.time_utils import fmt_delta, parse_close_time
from core.services import SettingsService

logger = logging.getLogger("admin.tracks_close")


def register_tracks_close_handlers(
    router: Router,
    *,
    settings: Optional[SettingsService],
    admin_id: int,
) -> None:
    @router.message(Command("tracks_close"), F.chat.type == ChatType.PRIVATE)
    async def tracks_close(message: Message) -> None:
        if not is_admin_message(message, admin_id):
            return
        if settings is None:
            await message.reply("Репозиторий настроек недоступен.")
            return
        if not message.text:
            return

        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            close_ts, _announced = await asyncio.to_thread(
                settings.get_tracks_close_state
            )
            await message.reply(
                "Использование: /tracks_close &lt;время&gt;\n"
                "Форматы (UTC):\n"
                "- HH:MM\n"
                "- YYYY-MM-DD HH:MM\n"
                "- ISO: 2025-12-20T23:00:00Z\n\n"
                "Текущее время закрытия треков: "
                f"{close_ts if close_ts is not None else 'не установлено'}"
            )
            return

        now_utc = datetime.now(UTC)
        close_dt = parse_close_time(parts[1], now_utc=now_utc)
        if close_dt is None:
            await message.reply("Не понял время. Пример: /tracks_close 23:00")
            return

        close_ts = int(close_dt.timestamp())
        delta = int(close_ts - int(now_utc.timestamp()))
        if close_dt <= now_utc:
            await asyncio.to_thread(settings.set_tracks_close, None)
            logger.info("Tracks close disabled by admin_id=%s", admin_id)
            await message.reply("Ок, изменение треков теперь открыто всегда.")
        else:
            await message.reply(
                "Подтвердите закрытие изменения треков:\n"
                f"Время (UTC): {close_dt:%Y-%m-%d %H:%M}\n"
                f"Наступит через: {fmt_delta(delta)}",
                reply_markup=tracks_close_confirm_kb(close_ts),
            )

    @router.callback_query(F.data == "tracks:close:cancel")
    async def tracks_close_cancel(cb: CallbackQuery) -> None:
        if not is_admin_callback(cb, admin_id):
            await cb.answer("Недостаточно прав", show_alert=True)
            return
        await cb.answer("Отменено")
        if cb.message:
            await cb.message.answer("Ок, отменил.")

    @router.callback_query(F.data.startswith("tracks:close:confirm:"))
    async def tracks_close_confirm(cb: CallbackQuery) -> None:
        if not is_admin_callback(cb, admin_id):
            await cb.answer("Недостаточно прав", show_alert=True)
            return
        if settings is None:
            await cb.answer("Настройки недоступны", show_alert=True)
            return
        data = cb.data or ""
        try:
            close_ts = int(data.split(":", 3)[3])
        except Exception:
            await cb.answer("Неверные данные", show_alert=True)
            return

        now_ts = int(datetime.now(UTC).timestamp())
        if close_ts <= now_ts:
            await cb.answer("Это время уже прошло", show_alert=True)
            return

        await asyncio.to_thread(settings.set_tracks_close, close_ts)
        close_dt = datetime.fromtimestamp(close_ts, tz=UTC)
        await cb.answer("Сохранено")
        if cb.message:
            await cb.message.answer(
                f"Готово. Изменение треков будет закрыто (UTC): "
                f"{close_dt:%Y-%m-%d %H:%M}"
            )
        logger.info(
            "Tracks close time set close_ts=%s by admin_id=%s",
            close_ts,
            admin_id,
        )
