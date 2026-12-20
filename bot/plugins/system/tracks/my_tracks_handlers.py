from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from bot.plugins.system.tracks.deps import TracksDeps
from bot.plugins.system.tracks.ui import closed_text, delete_keyboard

_LOG = logging.getLogger("tracks")


def register_my_tracks_handlers(router: Router, deps: TracksDeps) -> None:
    @router.message(Command("mytracks"), F.chat.type == ChatType.PRIVATE)
    async def mytracks(message: Message) -> None:
        _LOG.info(
            "Handling /mytracks user_id=%s username=%s",
            getattr(message.from_user, "id", None),
            getattr(message.from_user, "username", None),
        )
        if message.from_user is None:
            return
        max_tracks = await deps.max_tracks()
        list_limit = 50 if max_tracks == 0 else max_tracks
        rows = await asyncio.to_thread(
            deps.tracks.list_by_records,
            message.from_user.id,
            list_limit,
        )
        if not rows:
            await message.answer(
                "У вас пока нет добавленных треков. Добавить: /track"
            )
            return
        if max_tracks == 0:
            await message.answer(f"Ваши треки: {len(rows)}")
        else:
            await message.answer(
                f"Ваши треки (лимит: {max_tracks}): {len(rows)}"
            )
        for r in rows:
            text = f"<b>{r.artist}</b> — <b>{r.name}</b>\n{r.url or ''}\n"
            await message.answer(
                text, reply_markup=delete_keyboard(r.spotify_id)
            )

    @router.callback_query(F.data.startswith("track:del:"))
    async def delete_track(cb: CallbackQuery, bot: Bot) -> None:
        if not cb.from_user or not cb.data:
            await cb.answer()
            return

        closed, close_ts = await deps.is_closed()
        if closed and close_ts is not None:
            await cb.answer("Закрыто", show_alert=True)
            if cb.message:
                await cb.message.answer(closed_text(close_ts))
            return

        spotify_id = cb.data.split(":", 2)[2]
        deleted = await asyncio.to_thread(
            deps.tracks.delete_track_for_user,
            cb.from_user.id,
            spotify_id,
        )
        if deleted:
            await cb.answer("Удалено")
            if cb.message:
                try:
                    await bot.delete_message(
                        chat_id=cb.message.chat.id,
                        message_id=cb.message.message_id,
                    )
                except Exception:
                    try:
                        await cb.message.answer("Трек удалён.")
                    except Exception:
                        pass
                    _LOG.exception(
                        "Failed to delete track message chat_id=%s msg_id=%s",
                        cb.message.chat.id,
                        cb.message.message_id,
                    )
        else:
            await cb.answer("Не найден")
            if cb.message:
                await cb.message.answer("Не нашёл этот трек среди ваших.")

