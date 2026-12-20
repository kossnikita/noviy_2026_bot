from __future__ import annotations

import asyncio
import logging
import math
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.plugins.system.tracks.deps import TracksDeps
from bot.plugins.system.tracks.flow import edit_or_send
from bot.plugins.system.tracks.ui import (
    MY_TRACKS_PAGE_SIZE,
    TRACKS_DELASK_PREFIX,
    TRACKS_DELOK_PREFIX,
    TRACKS_MY_CB,
    delete_confirm_keyboard,
    delete_confirm_text,
    my_tracks_keyboard,
    my_tracks_text,
)
from bot.ui import Card, safe_answer, send_card

_LOG = logging.getLogger("tracks")


async def _load_page(
    deps: TracksDeps, user_id: int, page: int
) -> dict:
    max_tracks = await deps.max_tracks()
    closed, close_ts = await deps.is_closed()
    total = await asyncio.to_thread(deps.tracks.count_by_user, user_id)
    pages = max(1, math.ceil(total / MY_TRACKS_PAGE_SIZE)) if total else 1
    page = max(0, min(int(page), pages - 1))
    rows = []
    if total:
        rows = await asyncio.to_thread(
            deps.tracks.list_by_records,
            user_id,
            MY_TRACKS_PAGE_SIZE,
            page * MY_TRACKS_PAGE_SIZE,
        )
    return {
        "rows": rows,
        "total": total,
        "max_tracks": max_tracks,
        "page": page,
        "pages": pages,
        "closed": closed,
        "close_ts": close_ts,
    }


def _render_payload(state: dict) -> tuple[str, object]:
    text = my_tracks_text(
        rows=state["rows"],
        total=state["total"],
        max_tracks=state["max_tracks"],
        page=state["page"],
        pages=state["pages"],
        closed=state["closed"],
        close_ts=state["close_ts"],
    )
    keyboard = my_tracks_keyboard(
        rows=state["rows"],
        page=state["page"],
        pages=state["pages"],
        max_tracks=state["max_tracks"],
        total=state["total"],
        closed=state["closed"],
    )
    return text, keyboard


def _parse_page(data: Optional[str]) -> int:
    raw = data or ""
    if raw == TRACKS_MY_CB:
        return 0
    suffix = raw[len(TRACKS_MY_CB) :]
    if suffix.startswith(":"):
        try:
            return max(0, int(suffix[1:]))
        except ValueError:
            return 0
    return 0


def _is_private_callback(cb: CallbackQuery) -> bool:
    return bool(
        cb.message is not None
        and cb.message.chat.type == ChatType.PRIVATE
    )


def _parse_del_callback(
    data: Optional[str], prefix: str
) -> tuple[int, str] | None:
    raw = data or ""
    if not raw.startswith(prefix):
        return None
    rest = raw[len(prefix) :]
    parts = rest.split(":", 1)
    if len(parts) == 2:
        try:
            return max(0, int(parts[0])), parts[1]
        except ValueError:
            return None
    return None


def register_my_tracks_handlers(router: Router, deps: TracksDeps) -> None:
    @router.message(Command("mytracks"), F.chat.type == ChatType.PRIVATE)
    async def mytracks(message: Message, bot: Bot) -> None:
        _LOG.info(
            "Handling /mytracks user_id=%s username=%s",
            getattr(message.from_user, "id", None),
            getattr(message.from_user, "username", None),
        )
        if message.from_user is None:
            return
        state = await _load_page(deps, int(message.from_user.id), 0)
        text, keyboard = _render_payload(state)
        await send_card(
            bot,
            int(message.chat.id),
            text,
            reply_markup=keyboard,
        )

    @router.callback_query(
        (F.data == TRACKS_MY_CB) | F.data.startswith(TRACKS_MY_CB + ":")
    )
    async def my_tracks_callback(
        cb: CallbackQuery, bot: Bot
    ) -> None:
        if not _is_private_callback(cb):
            await safe_answer(cb, "Доступно только в личном чате с ботом", show_alert=True)
            return
        if cb.from_user is None or cb.message is None:
            await safe_answer(cb)
            return
        page = _parse_page(cb.data)
        state = await _load_page(deps, int(cb.from_user.id), page)
        text, keyboard = _render_payload(state)
        card = Card.from_message(bot, cb.message)
        await edit_or_send(
            bot,
            int(cb.message.chat.id),
            card,
            text,
            reply_markup=keyboard,
        )
        await safe_answer(cb)

    @router.callback_query(F.data.startswith("track:del:"))
    async def legacy_delete_ask(
        cb: CallbackQuery, bot: Bot
    ) -> None:
        if not _is_private_callback(cb):
            await safe_answer(cb, "Доступно только в личном чате с ботом", show_alert=True)
            return
        if cb.from_user is None or cb.message is None or not cb.data:
            await safe_answer(cb)
            return
        card = Card.from_message(bot, cb.message)
        spotify_id = cb.data.split(":", 2)[2]
        closed, _close_ts = await deps.is_closed()
        if closed:
            await safe_answer(cb, "Закрыто", show_alert=True)
            state = await _load_page(deps, int(cb.from_user.id), 0)
            text, keyboard = _render_payload(state)
            await edit_or_send(
                bot,
                int(cb.message.chat.id),
                card,
                text,
                reply_markup=keyboard,
            )
            return
        row = await asyncio.to_thread(
            deps.tracks.get_user_track, int(cb.from_user.id), spotify_id
        )
        if row is None:
            await safe_answer(cb, "Не найден", show_alert=True)
            state = await _load_page(deps, int(cb.from_user.id), 0)
            text, keyboard = _render_payload(state)
            await edit_or_send(
                bot,
                int(cb.message.chat.id),
                card,
                text,
                reply_markup=keyboard,
            )
            return
        await card.edit(
            delete_confirm_text(row),
            reply_markup=delete_confirm_keyboard(0, spotify_id),
        )
        await safe_answer(cb)

    @router.callback_query(F.data.startswith(TRACKS_DELASK_PREFIX))
    async def delete_ask(cb: CallbackQuery, bot: Bot) -> None:
        if not _is_private_callback(cb):
            await safe_answer(cb, "Доступно только в личном чате с ботом", show_alert=True)
            return
        if cb.from_user is None or cb.message is None:
            await safe_answer(cb)
            return
        parsed = _parse_del_callback(cb.data, TRACKS_DELASK_PREFIX)
        if parsed is None:
            await safe_answer(cb, "Неверные данные", show_alert=True)
            return
        page, spotify_id = parsed
        card = Card.from_message(bot, cb.message)
        closed, _close_ts = await deps.is_closed()
        if closed:
            await safe_answer(cb, "Закрыто", show_alert=True)
            state = await _load_page(deps, int(cb.from_user.id), page)
            text, keyboard = _render_payload(state)
            await edit_or_send(
                bot,
                int(cb.message.chat.id),
                card,
                text,
                reply_markup=keyboard,
            )
            return
        row = await asyncio.to_thread(
            deps.tracks.get_user_track, int(cb.from_user.id), spotify_id
        )
        if row is None:
            await safe_answer(cb, "Трек уже удалён", show_alert=True)
            state = await _load_page(deps, int(cb.from_user.id), page)
            text, keyboard = _render_payload(state)
            await edit_or_send(
                bot,
                int(cb.message.chat.id),
                card,
                text,
                reply_markup=keyboard,
            )
            return
        await card.edit(
            delete_confirm_text(row),
            reply_markup=delete_confirm_keyboard(page, spotify_id),
        )
        await safe_answer(cb)

    @router.callback_query(F.data.startswith(TRACKS_DELOK_PREFIX))
    async def delete_confirm(cb: CallbackQuery, bot: Bot) -> None:
        if not _is_private_callback(cb):
            await safe_answer(cb, "Доступно только в личном чате с ботом", show_alert=True)
            return
        if cb.from_user is None or cb.message is None:
            await safe_answer(cb)
            return
        parsed = _parse_del_callback(cb.data, TRACKS_DELOK_PREFIX)
        if parsed is None:
            await safe_answer(cb, "Неверные данные", show_alert=True)
            return
        page, spotify_id = parsed
        card = Card.from_message(bot, cb.message)
        user_id = int(cb.from_user.id)
        closed, _close_ts = await deps.is_closed()
        if closed:
            await safe_answer(cb, "Закрыто", show_alert=True)
            state = await _load_page(deps, user_id, page)
            text, keyboard = _render_payload(state)
            await edit_or_send(
                bot,
                int(cb.message.chat.id),
                card,
                text,
                reply_markup=keyboard,
            )
            return
        deleted = await asyncio.to_thread(
            deps.tracks.delete_track_for_user, user_id, spotify_id
        )
        state = await _load_page(deps, user_id, page)
        text, keyboard = _render_payload(state)
        await edit_or_send(
            bot,
            int(cb.message.chat.id),
            card,
            text,
            reply_markup=keyboard,
        )
        if deleted:
            await safe_answer(cb, "Удалено")
        else:
            await safe_answer(cb, "Трек уже удалён")
