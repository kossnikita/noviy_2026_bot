from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.enums import ChatType
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.plugins.system.tracks.deps import TracksDeps
from bot.plugins.system.tracks.flow import (
    arm_card_timeout,
    arm_query_timeout,
    card_payload,
    edit_or_send,
)
from bot.plugins.system.tracks.search import (
    PROMPT_TEXT,
    handle_query,
    show_closed,
    show_paused,
)
from bot.plugins.system.tracks.states import TrackStates
from bot.plugins.system.tracks.ui import (
    TRACKS_ADD_PREFIX,
    TRACKS_CANCEL_CB,
    TRACKS_MENU_CB,
    TRACKS_PICK_PREFIX,
    WAIT_CONFIRM_TIMEOUT_S,
    busy_keyboard,
    closed_text,
    confirm_keyboard,
    confirm_text,
    format_duration,
    navigate_keyboard,
    paused_text,
    prompt_keyboard,
    result_keyboard,
)
from bot.ui import Card, esc, safe_answer, send_card

_LOG = logging.getLogger("tracks")


def _is_stale_callback(cb_data: Optional[str], data: dict[str, Any], token: str) -> bool:
    return not cb_data or data.get("token") != token


async def _stale_card(
    cb: CallbackQuery,
    card: Optional[Card],
    *,
    text: str = "Карточка устарела — откройте /track",
) -> None:
    if card is not None:
        await card.edit_markup(None)
    await safe_answer(cb, text, show_alert=True)


def _is_private_callback(cb: CallbackQuery) -> bool:
    return bool(
        cb.message is not None
        and cb.message.chat.type == ChatType.PRIVATE
    )


def register_add_handlers(router: Router, deps: TracksDeps) -> None:
    @router.message(Command("track"), F.chat.type == ChatType.PRIVATE)
    async def cmd_track(message: Message, state: FSMContext, bot: Bot) -> None:
        _LOG.info(
            "Handling /track user_id=%s username=%s text=%r",
            getattr(message.from_user, "id", None),
            getattr(message.from_user, "username", None),
            message.text,
        )
        if message.from_user is None:
            return
        key = (int(message.chat.id), int(message.from_user.id))
        deps.timeouts.cancel(key)
        args = (message.text or "").split(maxsplit=1)
        if len(args) == 1:
            await state.clear()
            closed, close_ts = await deps.is_closed()
            if closed:
                await show_closed(
                    bot=bot,
                    chat_id=int(message.chat.id),
                    state=state,
                    deps=deps,
                    close_ts=close_ts,
                )
                return
            if await deps.is_paused():
                await show_paused(
                    bot=bot,
                    chat_id=int(message.chat.id),
                    state=state,
                )
                return
            await state.set_state(TrackStates.waiting_query)
            await state.update_data(
                card=None,
                token=None,
                candidates=None,
                candidate=None,
            )
            card = await send_card(
                bot,
                int(message.chat.id),
                PROMPT_TEXT,
                reply_markup=prompt_keyboard(),
            )
            await state.update_data(card=card_payload(card))
            arm_query_timeout(
                deps=deps,
                state=state,
                bot=bot,
                chat_id=int(message.chat.id),
                user_id=int(message.from_user.id),
                card=card,
            )
            return
        await state.clear()
        await handle_query(message, state, args[1], deps, bot=bot)

    @router.callback_query(F.data == TRACKS_MENU_CB)
    async def menu_add_track(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not _is_private_callback(cb):
            await safe_answer(cb, "Доступно только в личном чате с ботом", show_alert=True)
            return
        await safe_answer(cb)
        if cb.message is None or cb.from_user is None:
            return
        chat_id = int(cb.message.chat.id)
        user_id = int(cb.from_user.id)
        key = (chat_id, user_id)
        deps.timeouts.cancel(key)
        card = Card.from_message(bot, cb.message)
        closed, close_ts = await deps.is_closed()
        if closed:
            await show_closed(
                bot=bot,
                chat_id=chat_id,
                state=state,
                deps=deps,
                card=card,
                close_ts=close_ts,
            )
            return
        if await deps.is_paused():
            await show_paused(
                bot=bot,
                chat_id=chat_id,
                state=state,
                card=card,
            )
            return
        await state.set_state(TrackStates.waiting_query)
        await state.update_data(
            card=card_payload(card),
            token=None,
            candidates=None,
            candidate=None,
        )
        await card.edit(PROMPT_TEXT, reply_markup=prompt_keyboard())
        arm_query_timeout(
            deps=deps,
            state=state,
            bot=bot,
            chat_id=chat_id,
            user_id=user_id,
            card=card,
        )

    @router.message(
        TrackStates.waiting_query,
        F.chat.type == ChatType.PRIVATE,
        F.text,
        F.text.startswith("/"),
    )
    async def command_while_waiting_query(
        message: Message, state: FSMContext
    ) -> None:
        if message.from_user is None:
            raise SkipHandler
        deps.timeouts.cancel((int(message.chat.id), int(message.from_user.id)))
        await state.clear()
        raise SkipHandler

    @router.message(
        TrackStates.waiting_confirm,
        F.chat.type == ChatType.PRIVATE,
        F.text,
        F.text.startswith("/"),
    )
    async def command_while_waiting_confirm(
        message: Message, state: FSMContext
    ) -> None:
        if message.from_user is None:
            raise SkipHandler
        deps.timeouts.cancel((int(message.chat.id), int(message.from_user.id)))
        await state.clear()
        raise SkipHandler

    @router.message(
        StateFilter(TrackStates.waiting_query, TrackStates.waiting_confirm),
        F.chat.type == ChatType.PRIVATE,
        F.text,
        ~F.text.startswith("/"),
    )
    async def got_query(message: Message, state: FSMContext, bot: Bot) -> None:
        if message.from_user is None:
            return
        deps.timeouts.cancel((int(message.chat.id), int(message.from_user.id)))
        await handle_query(message, state, message.text or "", deps, bot=bot)

    @router.callback_query(F.data == TRACKS_CANCEL_CB)
    async def cancel(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not _is_private_callback(cb):
            await safe_answer(cb, "Доступно только в личном чате с ботом", show_alert=True)
            return
        if cb.from_user is None:
            await safe_answer(cb)
            return
        card = (
            Card.from_message(bot, cb.message) if cb.message else None
        )
        if cb.message:
            deps.timeouts.cancel(
                (int(cb.message.chat.id), int(cb.from_user.id))
            )
        await state.clear()
        if card is not None:
            await card.edit(
                "Поиск отменён. Что дальше?",
                reply_markup=navigate_keyboard(),
            )
        await safe_answer(cb, "Отменено")

    @router.callback_query(F.data.startswith(TRACKS_PICK_PREFIX))
    async def pick_candidate(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not _is_private_callback(cb):
            await safe_answer(cb, "Доступно только в личном чате с ботом", show_alert=True)
            return
        if cb.from_user is None or cb.message is None or not cb.data:
            await safe_answer(cb)
            return
        card = Card.from_message(bot, cb.message)
        parts = cb.data.split(":")
        # track:pick:<token>:<index>
        if len(parts) != 4:
            await _stale_card(cb, card)
            return
        token = parts[2]
        data = await state.get_data()
        if _is_stale_callback(cb.data, data, token):
            await _stale_card(cb, card)
            return
        candidates = data.get("candidates") or []
        try:
            index = int(parts[3])
            candidate = candidates[index]
        except (TypeError, ValueError, IndexError):
            await _stale_card(cb, card)
            return

        chat_id = int(cb.message.chat.id)
        user_id = int(cb.from_user.id)
        deps.timeouts.cancel((chat_id, user_id))

        duration_ms = int(candidate.get("duration_ms") or 0)
        max_duration_ms = await deps.max_duration_ms()
        if duration_ms > max_duration_ms:
            await state.clear()
            artist = esc(candidate.get("artist") or "—")
            name = esc(candidate.get("name") or "—")
            duration_text = format_duration(duration_ms)
            max_duration_text = format_duration(max_duration_ms)
            await card.edit(
                "❌ <b>Трек слишком длинный</b>\n\n"
                f"<b>{artist}</b> — <b>{name}</b>\n"
                f"Длительность: {duration_text} · "
                f"максимум: {max_duration_text}.\n\n"
                "Выберите другой трек.",
                reply_markup=navigate_keyboard(),
            )
            await safe_answer(
                cb,
                f"Трек слишком длинный: максимум {max_duration_text}",
                show_alert=True,
            )
            return

        await state.set_state(TrackStates.waiting_confirm)
        await state.update_data(
            candidate=candidate,
            card=card_payload(card),
        )
        await card.edit(
            confirm_text(candidate),
            reply_markup=confirm_keyboard(token),
        )
        arm_card_timeout(
            deps=deps,
            state=state,
            bot=bot,
            chat_id=chat_id,
            user_id=user_id,
            card=card,
            expected_state=TrackStates.waiting_confirm.state,
            timeout_s=WAIT_CONFIRM_TIMEOUT_S,
        )
        await safe_answer(cb)

    @router.callback_query(F.data.startswith(TRACKS_ADD_PREFIX))
    async def confirm_add(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not _is_private_callback(cb):
            await safe_answer(cb, "Доступно только в личном чате с ботом", show_alert=True)
            return
        if cb.from_user is None or not cb.data:
            await safe_answer(cb)
            return
        card = (
            Card.from_message(bot, cb.message) if cb.message else None
        )
        data = await state.get_data()
        token = cb.data[len(TRACKS_ADD_PREFIX) :]
        candidate = data.get("candidate")
        if _is_stale_callback(cb.data, data, token) or not candidate:
            await _stale_card(
                cb,
                card,
                text="Подтверждение устарело — откройте /track",
            )
            return

        chat_id = int(cb.message.chat.id) if cb.message else int(cb.from_user.id)
        user_id = int(cb.from_user.id)
        deps.timeouts.cancel((chat_id, user_id))

        duration_ms = int(candidate.get("duration_ms") or 0)
        max_duration_ms = await deps.max_duration_ms()
        if duration_ms > max_duration_ms:
            await state.clear()
            artist = esc(candidate.get("artist") or "—")
            name = esc(candidate.get("name") or "—")
            duration_text = format_duration(duration_ms)
            max_duration_text = format_duration(max_duration_ms)
            await edit_or_send(
                bot,
                chat_id,
                card,
                "❌ <b>Трек слишком длинный</b>\n\n"
                f"<b>{artist}</b> — <b>{name}</b>\n"
                f"Длительность: {duration_text} · "
                f"максимум: {max_duration_text}.\n\n"
                "Выберите другой трек.",
                reply_markup=navigate_keyboard(),
            )
            await safe_answer(
                cb,
                f"Трек слишком длинный: максимум {max_duration_text}",
                show_alert=True,
            )
            return

        await safe_answer(cb, "Добавляю…")

        if card is not None:
            await card.edit(
                f"Добавляю: <b>{esc(candidate.get('artist') or '—')}</b> — "
                f"<b>{esc(candidate.get('name') or '—')}</b>…",
                reply_markup=busy_keyboard("Добавляю…"),
            )

        spotify_id = str(candidate.get("spotify_id") or "")
        try:
            result = await asyncio.to_thread(
                deps.tracks.add_track_for_user,
                user_id=user_id,
                spotify_id=spotify_id,
                name=str(candidate.get("name") or ""),
                artist=str(candidate.get("artist") or ""),
                url=candidate.get("url"),
            )
        except Exception:
            _LOG.exception("Failed to add track for user_id=%s", user_id)
            await state.clear()
            await edit_or_send(
                bot,
                chat_id,
                card,
                "При добавлении трека произошла ошибка. Попробуйте позже.",
                reply_markup=result_keyboard(
                    can_add_more=True, show_my_tracks=False
                ),
            )
            return

        await state.clear()
        artist = f"<b>{esc(candidate.get('artist') or '—')}</b>"
        title = f"<b>{esc(candidate.get('name') or '—')}</b>"
        track_line = f"{artist} — {title}"

        if result.status == "closed":
            close_ts = await deps.get_close_ts()
            await edit_or_send(
                bot,
                chat_id,
                card,
                closed_text(close_ts),
                reply_markup=result_keyboard(
                    can_add_more=False, show_my_tracks=True
                ),
            )
            return
        if result.status == "paused":
            await edit_or_send(
                bot,
                chat_id,
                card,
                paused_text(),
                reply_markup=result_keyboard(
                    can_add_more=False, show_my_tracks=True
                ),
            )
            return
        if result.status == "duplicate":
            await edit_or_send(
                bot,
                chat_id,
                card,
                f"Этот трек уже есть в общем списке.\n\n{track_line}",
                reply_markup=result_keyboard(
                    can_add_more=True, show_my_tracks=True
                ),
            )
            return
        if result.status == "limit":
            limit = result.limit or 0
            await edit_or_send(
                bot,
                chat_id,
                card,
                f"Лимит треков: {limit}.\n"
                "Удалите трек через /mytracks.",
                reply_markup=result_keyboard(
                    can_add_more=False, show_my_tracks=True
                ),
            )
            return
        if result.status != "ok":
            await edit_or_send(
                bot,
                chat_id,
                card,
                "При добавлении трека произошла ошибка. Попробуйте позже.",
                reply_markup=result_keyboard(
                    can_add_more=True, show_my_tracks=False
                ),
            )
            return

        lines = ["✅ <b>Готово!</b> Трек добавлен в общий список.", "", track_line]
        can_add_more = True
        if result.limit and result.remaining is not None:
            lines.extend(
                ["", f"Осталось: {result.remaining} из {result.limit}."]
            )
            can_add_more = result.remaining > 0
        await edit_or_send(
            bot,
            chat_id,
            card,
            "\n".join(lines),
            reply_markup=result_keyboard(
                can_add_more=can_add_more, show_my_tracks=True
            ),
        )
