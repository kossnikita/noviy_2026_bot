from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.plugins.system.tracks.deps import TracksDeps
from bot.plugins.system.tracks.search import handle_query
from bot.plugins.system.tracks.states import TrackStates
from bot.plugins.system.tracks.ui import (
    TRACKS_MENU_CB,
    WAIT_CONFIRM_TIMEOUT_S,
    WAIT_QUERY_TIMEOUT_S,
    closed_text,
    confirm_keyboard,
)

_LOG = logging.getLogger("tracks")


def register_add_handlers(router: Router, deps: TracksDeps) -> None:
    @router.message(Command("track"), F.chat.type == ChatType.PRIVATE)
    async def cmd_track(message: Message, state: FSMContext) -> None:
        _LOG.info(
            "Handling /track user_id=%s username=%s text=%r",
            getattr(message.from_user, "id", None),
            getattr(message.from_user, "username", None),
            message.text,
        )
        args = (message.text or "").split(maxsplit=1)
        if len(args) == 1:
            closed, close_ts = await deps.is_closed()
            if closed and close_ts is not None:
                await message.answer(closed_text(close_ts))
                return
            await state.set_state(TrackStates.waiting_query)
            if message.from_user is not None:
                deps.timeouts.arm(
                    key=(message.chat.id, message.from_user.id),
                    state=state,
                    expected_state=TrackStates.waiting_query.state,
                    timeout_s=WAIT_QUERY_TIMEOUT_S,
                )
            await message.answer(
                "Отправьте ссылку Spotify или название трека (можно с исполнителем)."
            )
            return
        await handle_query(message, state, args[1])

    @router.callback_query(F.data == TRACKS_MENU_CB)
    async def menu_add_track(cb: CallbackQuery, state: FSMContext) -> None:
        await cb.answer()
        closed, close_ts = await deps.is_closed()
        if closed and close_ts is not None:
            if cb.message:
                await cb.message.answer(closed_text(close_ts))
            return
        await state.set_state(TrackStates.waiting_query)
        if cb.message and cb.from_user:
            deps.timeouts.arm(
                key=(cb.message.chat.id, cb.from_user.id),
                state=state,
                expected_state=TrackStates.waiting_query.state,
                timeout_s=WAIT_QUERY_TIMEOUT_S,
            )
        if cb.message:
            await cb.message.answer(
                "Отправьте ссылку Spotify или название трека (можно с исполнителем)."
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
        deps.timeouts.cancel((message.chat.id, message.from_user.id))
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
        deps.timeouts.cancel((message.chat.id, message.from_user.id))
        await state.clear()
        raise SkipHandler

    @router.message(
        TrackStates.waiting_query,
        F.chat.type == ChatType.PRIVATE,
        F.text,
        ~F.text.startswith("/"),
    )
    async def got_query(message: Message, state: FSMContext) -> None:
        if message.from_user is not None:
            deps.timeouts.cancel(
                (message.chat.id, message.from_user.id)
            )
        await handle_query(message, state, message.text or "")

    @router.callback_query(F.data == "track:cancel")
    async def cancel(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        prompt = cb.message
        if cb.message and cb.from_user:
            deps.timeouts.cancel(
                (cb.message.chat.id, cb.from_user.id)
            )
        await cb.answer("Отменено")
        try:
            await state.update_data(candidate=None)
        except Exception:
            pass
        await state.set_state(TrackStates.waiting_query)
        if cb.message and cb.from_user:
            try:
                deps.timeouts.arm(
                    key=(cb.message.chat.id, cb.from_user.id),
                    state=state,
                    expected_state=TrackStates.waiting_query.state,
                    timeout_s=WAIT_QUERY_TIMEOUT_S,
                )
            except Exception:
                _LOG.exception("Failed to arm query timeout")
        if cb.message:
            await cb.message.answer(
                "Пришли новый трек. Попробуй ссылку, если не находит по названию."
            )
        if prompt is not None:
            try:
                await bot.delete_message(
                    chat_id=prompt.chat.id,
                    message_id=prompt.message_id,
                )
            except Exception as e:
                _LOG.exception("Failed to delete message: %s", e)

    @router.callback_query(F.data.startswith("track:add:"))
    async def confirm_add(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        prompt = cb.message
        if not cb.from_user or not cb.data:
            await cb.answer()
            return

        if cb.message:
            deps.timeouts.cancel(
                (cb.message.chat.id, cb.from_user.id)
            )

        try:
            data = await state.get_data()
            cand = (data or {}).get("candidate")
            if not cand:
                await cb.answer("Нет данных для добавления")
                return

            spotify_id = cb.data.split(":", 2)[2]
            if spotify_id != cand.get("spotify_id"):
                await cb.answer("Устаревшее подтверждение")
                return

            result = await asyncio.to_thread(
                deps.tracks.add_track_for_user,
                user_id=cb.from_user.id,
                spotify_id=spotify_id,
                name=cand.get("name") or "",
                artist=cand.get("artist") or "",
                url=cand.get("url"),
            )
            await state.clear()

            if result.status == "closed":
                await cb.answer("Закрыто", show_alert=True)
                if cb.message:
                    cd = await deps.get_close_ts()
                    await cb.message.answer(
                        closed_text(cd) if cd else closed_text(0)
                    )
                return
            if result.status == "duplicate":
                await cb.answer("Уже добавлен")
                if cb.message:
                    await cb.message.answer(
                        "Этот трек уже добавлен кем-то."
                    )
                return
            if result.status == "limit":
                limit = result.limit or 0
                await cb.answer("Лимит")
                if cb.message:
                    await cb.message.answer(
                        f"Лимит треков: {limit}. Удалите трек через /mytracks."
                    )
                return
            if result.status != "ok":
                await cb.answer("Ошибка")
                if cb.message:
                    await cb.message.answer(
                        "При добавлении трека произошла ошибка. Попробуйте позже."
                    )
                return

            await cb.answer("Добавлено")
            if cb.message:
                remaining_text = ""
                if (
                    result.limit
                    and result.remaining is not None
                    and result.remaining > 0
                ):
                    remaining_text = (
                        f" У вас осталось {result.remaining} из {result.limit} треков."
                        " Добавить ещё трек: /track"
                    )
                await cb.message.answer(
                    "Готово! Трек добавлен в общий список."
                    + remaining_text
                )
        finally:
            if prompt is not None:
                try:
                    await bot.delete_message(
                        chat_id=prompt.chat.id,
                        message_id=prompt.message_id,
                    )
                except Exception as e:
                    _LOG.exception("Failed to delete message: %s", e)

