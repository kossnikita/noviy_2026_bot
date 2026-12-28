from __future__ import annotations

import asyncio
import logging
import secrets
from typing import Any, Optional

from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.integrations.spotify_client import SpotifyClient, SpotifyTrack
from bot.plugins.system.tracks.deps import TracksDeps
from bot.plugins.system.tracks.flow import (
    arm_card_timeout,
    arm_query_timeout,
    card_from_data,
    card_payload,
    edit_or_send,
)
from bot.plugins.system.tracks.states import TrackStates
from bot.plugins.system.tracks.ui import (
    WAIT_CONFIRM_TIMEOUT_S,
    busy_keyboard,
    candidates_keyboard,
    candidates_text,
    closed_text,
    paused_text,
    prompt_keyboard,
    result_keyboard,
)
from bot.ui import Card, esc

_LOG = logging.getLogger("tracks")

SEARCH_RESULTS_LIMIT = 4
PROMPT_TEXT = (
    "Отправьте ссылку Spotify или название трека (можно с исполнителем)."
)
SEARCH_ERROR_TEXT = (
    "Не смог найти трек в Spotify.\n"
    "Пришлите другой запрос или ссылку Spotify."
)
SEARCH_FAILED_TEXT = (
    "Ошибка при поиске Spotify.\n"
    "Попробуйте ещё раз или пришлите другой запрос."
)


def candidate_dict(track: SpotifyTrack) -> dict[str, Any]:
    return {
        "spotify_id": track.spotify_id,
        "name": track.name,
        "artist": track.artist,
        "url": track.url,
        "duration_ms": int(track.duration_ms or 0),
    }


async def show_closed(
    *,
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    deps: TracksDeps,
    card: Optional[Card] = None,
    close_ts: int | None = None,
) -> Card:
    await state.clear()
    return await edit_or_send(
        bot,
        chat_id,
        card,
        closed_text(close_ts),
        reply_markup=result_keyboard(
            can_add_more=False, show_my_tracks=True
        ),
    )


async def show_paused(
    *,
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    card: Optional[Card] = None,
) -> Card:
    await state.clear()
    return await edit_or_send(
        bot,
        chat_id,
        card,
        paused_text(),
        reply_markup=result_keyboard(
            can_add_more=False, show_my_tracks=True
        ),
    )


async def show_limit_reached(
    *,
    bot: Bot,
    chat_id: int,
    state: FSMContext,
    card: Optional[Card],
    limit: int,
) -> Card:
    await state.clear()
    return await edit_or_send(
        bot,
        chat_id,
        card,
        f"Лимит треков: {limit}.\n"
        "Сначала удалите один из своих треков через /mytracks.",
        reply_markup=result_keyboard(
            can_add_more=False, show_my_tracks=True
        ),
    )


async def handle_query(
    message: Message,
    state: FSMContext,
    query: str,
    deps: TracksDeps,
    *,
    bot: Optional[Bot] = None,
) -> None:
    resolved_bot = bot or message.bot
    if resolved_bot is None or message.from_user is None:
        return
    chat_id = int(message.chat.id)
    user_id = int(message.from_user.id)
    data = await state.get_data()
    card = card_from_data(resolved_bot, data)
    query = (query or "").strip()

    if not query or query.startswith("/"):
        await state.set_state(TrackStates.waiting_query)
        card = await edit_or_send(
            resolved_bot,
            chat_id,
            card,
            PROMPT_TEXT,
            reply_markup=prompt_keyboard(),
        )
        await state.update_data(card=card_payload(card))
        arm_query_timeout(
            deps=deps,
            state=state,
            bot=resolved_bot,
            chat_id=chat_id,
            user_id=user_id,
            card=card,
        )
        return

    closed, close_ts = await deps.is_closed()
    if closed:
        deps.timeouts.cancel((chat_id, user_id))
        await show_closed(
            bot=resolved_bot,
            chat_id=chat_id,
            state=state,
            deps=deps,
            card=card,
            close_ts=close_ts,
        )
        return

    if await deps.is_paused():
        deps.timeouts.cancel((chat_id, user_id))
        await show_paused(
            bot=resolved_bot,
            chat_id=chat_id,
            state=state,
            card=card,
        )
        return

    if not deps.spotify.is_configured():
        _LOG.error("Spotify client not configured")
        deps.timeouts.cancel((chat_id, user_id))
        await state.clear()
        await edit_or_send(
            resolved_bot,
            chat_id,
            card,
            "Spotify не настроен. Сообщите администратору.",
            reply_markup=result_keyboard(
                can_add_more=False, show_my_tracks=False
            ),
        )
        return

    max_tracks = await deps.max_tracks()
    if max_tracks != 0:
        count = await asyncio.to_thread(deps.tracks.count_by_user, user_id)
        if count >= max_tracks:
            _LOG.debug(
                "User %s reached max tracks limit %s", user_id, max_tracks
            )
            deps.timeouts.cancel((chat_id, user_id))
            await show_limit_reached(
                bot=resolved_bot,
                chat_id=chat_id,
                state=state,
                card=card,
                limit=max_tracks,
            )
            return

    card = await edit_or_send(
        resolved_bot,
        chat_id,
        card,
        f"🔎 Ищу: <b>{esc(query)}</b>…",
        reply_markup=busy_keyboard("Ищу…"),
    )
    await state.update_data(card=card_payload(card))

    try:
        spotify_id = SpotifyClient.parse_spotify_track_id(query)
        if spotify_id:
            track = await asyncio.to_thread(
                deps.spotify.get_track, spotify_id
            )
            tracks = [track] if track else []
        else:
            tracks = await asyncio.to_thread(
                deps.spotify.search_tracks,
                query,
                limit=SEARCH_RESULTS_LIMIT,
            )
    except Exception as e:
        _LOG.warning("Spotify lookup failed: %s", e)
        tracks = None

    if tracks is None:
        await state.set_state(TrackStates.waiting_query)
        card = await edit_or_send(
            resolved_bot,
            chat_id,
            card,
            SEARCH_FAILED_TEXT,
            reply_markup=prompt_keyboard(),
        )
        await state.update_data(
            card=card_payload(card),
            token=None,
            candidates=None,
            candidate=None,
        )
        arm_query_timeout(
            deps=deps,
            state=state,
            bot=resolved_bot,
            chat_id=chat_id,
            user_id=user_id,
            card=card,
        )
        return

    if not tracks:
        await state.set_state(TrackStates.waiting_query)
        card = await edit_or_send(
            resolved_bot,
            chat_id,
            card,
            SEARCH_ERROR_TEXT,
            reply_markup=prompt_keyboard(),
        )
        await state.update_data(
            card=card_payload(card),
            token=None,
            candidates=None,
            candidate=None,
        )
        arm_query_timeout(
            deps=deps,
            state=state,
            bot=resolved_bot,
            chat_id=chat_id,
            user_id=user_id,
            card=card,
        )
        return

    candidates = [candidate_dict(track) for track in tracks]
    token = secrets.token_hex(4)
    await state.set_state(TrackStates.waiting_confirm)
    await state.update_data(
        token=token,
        candidates=candidates,
        candidate=None,
        card=card_payload(card),
    )
    arm_card_timeout(
        deps=deps,
        state=state,
        bot=resolved_bot,
        chat_id=chat_id,
        user_id=user_id,
        card=card,
        expected_state=TrackStates.waiting_confirm.state,
        timeout_s=WAIT_CONFIRM_TIMEOUT_S,
    )
    final_card = await edit_or_send(
        resolved_bot,
        chat_id,
        card,
        candidates_text(candidates),
        reply_markup=candidates_keyboard(token, candidates),
    )
    if final_card is not card:
        await state.update_data(card=card_payload(final_card))
    _LOG.info(
        "Candidate tracks prepared user_id=%s count=%s",
        user_id,
        len(candidates),
    )
