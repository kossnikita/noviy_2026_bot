from __future__ import annotations

import asyncio
import logging

from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.integrations.spotify_client import SpotifyClient
from bot.plugins.system.tracks.deps import TracksDeps
from bot.plugins.system.tracks.states import TrackStates
from bot.plugins.system.tracks.ui import (
    WAIT_CONFIRM_TIMEOUT_S,
    closed_text,
    confirm_keyboard,
)

_LOG = logging.getLogger("tracks")


async def handle_query(
    message: Message,
    state: FSMContext,
    query: str,
    deps: TracksDeps,
) -> None:
    closed, close_ts = await deps.is_closed()
    if closed and close_ts is not None:
        await message.answer(closed_text(close_ts))
        return

    if query.startswith("/"):
        await message.answer(
            "Пожалуйста, отправьте ссылку Spotify или название трека, а не команду."
        )
        return

    if not deps.spotify.is_configured():
        _LOG.error("Spotify client not configured")
        await message.answer(
            "Spotify не настроен. Сообщите администратору."
        )
        return

    if message.from_user is None:
        return

    user_id = message.from_user.id
    max_tracks = await deps.max_tracks()
    if max_tracks != 0:
        count = await asyncio.to_thread(
            deps.tracks.count_by_user, user_id
        )
        if count >= max_tracks:
            _LOG.debug(
                "User %s reached max tracks limit %s",
                user_id,
                max_tracks,
            )
            await message.answer(
                f"Лимит треков: {max_tracks}. "
                "Сначала удалите один из своих треков через /mytracks."
            )
            return

    try:
        spotify_id = SpotifyClient.parse_spotify_track_id(query)
        if spotify_id:
            track = await asyncio.to_thread(
                deps.spotify.get_track, spotify_id
            )
        else:
            track = await asyncio.to_thread(
                deps.spotify.search_track, query
            )
            if not track:
                await message.answer(
                    "Не смог найти трек в Spotify. "
                    "Попробуйте ссылку или более точный запрос."
                )
                return

        await state.update_data(
            candidate={
                "spotify_id": track.spotify_id,
                "name": track.name,
                "artist": track.artist,
                "url": track.url,
            }
        )
        await state.set_state(TrackStates.waiting_confirm)

        try:
            key = (message.chat.id, user_id)
            deps.timeouts.arm(
                key=key,
                state=state,
                expected_state=TrackStates.waiting_confirm.state,
                timeout_s=WAIT_CONFIRM_TIMEOUT_S,
            )
        except Exception:
            _LOG.exception("Failed to arm confirm timeout")

        text = (
            f"Нашёл трек:\n<b>{track.artist}</b> — <b>{track.name}</b>"
        )
        if track.url:
            text += f"\n{track.url}"
        text += "\n\nЭто тот трек?"
        await message.answer(
            text, reply_markup=confirm_keyboard(track.spotify_id)
        )

        _LOG.info(
            "Candidate track prepared user_id=%s spotify_id=%s",
            user_id,
            track.spotify_id,
        )
    except Exception as e:
        _LOG.warning("Spotify lookup failed: %s", e)
        await message.answer(
            "Ошибка при поиске Spotify. Попробуйте позже."
        )

