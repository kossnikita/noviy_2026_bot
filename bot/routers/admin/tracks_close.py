from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardMarkup, CallbackQuery, Message

from bot.plugins.system.tracks.ui import TRACKS_ADMIN_CB
from bot.routers.admin.dashboard import (
    AdminDeps,
    card_from_data,
    card_payload,
    edit_or_send_card,
    load_dashboard_state,
    tracks_settings_markup,
    tracks_settings_text,
)
from bot.routers.admin.guards import is_admin_callback, is_admin_message
from bot.routers.admin.keyboards import (
    ADMIN_CLOSE_CLEAR_CB,
    ADMIN_CLOSE_SET_CB,
    ADMIN_DURATION_CUSTOM_CB,
    ADMIN_DURATION_SET_PREFIX,
    ADMIN_LIMIT_CUSTOM_CB,
    ADMIN_LIMIT_SET_PREFIX,
    ADMIN_TRACKS_CB,
    tracks_close_confirm_kb,
)
from bot.routers.admin.states import AdminStates
from bot.routers.admin.time_utils import fmt_delta, parse_close_time
from bot.ui import Card, btn, esc, kb, local_time_html, safe_answer

logger = logging.getLogger("admin.tracks_close")


def parse_duration_ms(value: str) -> Optional[int]:
    raw = (value or "").strip()
    if not raw:
        return None
    if ":" in raw:
        parts = raw.split(":")
        if len(parts) != 2:
            return None
        try:
            minutes = int(parts[0])
            seconds = int(parts[1])
        except ValueError:
            return None
        if minutes < 0 or seconds < 0 or seconds >= 60:
            return None
        total = minutes * 60 + seconds
        if total <= 0:
            return None
        return total * 1000
    try:
        seconds = int(raw)
    except ValueError:
        return None
    if seconds <= 0:
        return None
    return seconds * 1000


def register_tracks_close_handlers(
    router: Router, *, deps: AdminDeps
) -> None:
    settings = deps.settings

    async def _tracks_card_payload() -> tuple[str, InlineKeyboardMarkup]:
        dash = await load_dashboard_state(deps)
        return tracks_settings_text(dash), tracks_settings_markup(dash)

    async def _show_tracks_card(
        cb: CallbackQuery,
        bot: Bot,
        *,
        answer_text: Optional[str] = None,
    ) -> None:
        text, keyboard = await _tracks_card_payload()
        if cb.message:
            card = Card.from_message(bot, cb.message)
            await edit_or_send_card(
                bot,
                int(cb.message.chat.id),
                card,
                text,
                reply_markup=keyboard,
            )
        await safe_answer(cb, answer_text)

    @router.message(Command("tracks_close"), F.chat.type == ChatType.PRIVATE)
    async def tracks_close(message: Message, state: FSMContext) -> None:
        if not await is_admin_message(message, deps.users):
            return
        await state.clear()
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
            current = (
                local_time_html(int(close_ts))
                if close_ts is not None
                else "не установлено"
            )
            await message.reply(
                "Использование: /tracks_close &lt;время&gt;\n"
                f"Часовой пояс ввода: {esc(deps.timezone_name)}\n"
                "Форматы:\n"
                "- HH:MM\n"
                "- YYYY-MM-DD HH:MM\n"
                "- ISO: 2025-12-20T23:00:00Z\n\n"
                f"Текущее время закрытия треков: {current}"
            )
            return

        now_utc = datetime.now(UTC)
        close_dt = parse_close_time(
            parts[1],
            now_utc=now_utc,
            tz_name=deps.timezone_name,
        )
        if close_dt is None:
            await message.reply(
                "Не понял время. Пример: /tracks_close 23:00"
            )
            return

        close_ts = int(close_dt.timestamp())
        delta = int(close_ts - int(now_utc.timestamp()))
        if close_dt <= now_utc:
            await asyncio.to_thread(settings.set_tracks_close, None)
            logger.info(
                "Tracks close disabled by admin_id=%s",
                message.from_user.id if message.from_user else 0,
            )
            await message.reply("Ок, изменение треков теперь открыто всегда.")
        else:
            await message.reply(
                "Подтвердите закрытие изменения треков:\n"
                f"Время: {local_time_html(close_ts)}\n"
                f"Наступит через: {fmt_delta(delta)}",
                reply_markup=tracks_close_confirm_kb(close_ts),
            )

    @router.callback_query(
        F.data.in_({TRACKS_ADMIN_CB, ADMIN_TRACKS_CB})
    )
    async def tracks_admin_cb(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        await state.clear()
        await _show_tracks_card(cb, bot)

    @router.callback_query(F.data.startswith(ADMIN_LIMIT_SET_PREFIX))
    async def tracks_limit_preset(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if settings is None:
            await safe_answer(
                cb, "Репозиторий настроек недоступен.", show_alert=True
            )
            return
        raw = (cb.data or "")[len(ADMIN_LIMIT_SET_PREFIX) :]
        try:
            value = int(raw)
        except ValueError:
            await safe_answer(cb, "Неверные данные", show_alert=True)
            return
        if value < 0:
            await safe_answer(cb, "Значение не может быть отрицательным.")
            return
        await state.clear()
        await asyncio.to_thread(settings.set_max_tracks_per_user, value)
        await _show_tracks_card(cb, bot, answer_text="Лимит обновлён")

    @router.callback_query(F.data.startswith(ADMIN_DURATION_SET_PREFIX))
    async def tracks_duration_preset(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if settings is None:
            await safe_answer(
                cb, "Репозиторий настроек недоступен.", show_alert=True
            )
            return
        raw = (cb.data or "")[len(ADMIN_DURATION_SET_PREFIX) :]
        try:
            seconds = int(raw)
        except ValueError:
            await safe_answer(cb, "Неверные данные", show_alert=True)
            return
        if seconds <= 0:
            await safe_answer(cb, "Значение должно быть больше нуля.")
            return
        await state.clear()
        await asyncio.to_thread(
            settings.set_max_track_duration_ms, seconds * 1000
        )
        logger.info(
            "Max track duration set to %ss by admin_id=%s",
            seconds,
            cb.from_user.id if cb.from_user else 0,
        )
        await _show_tracks_card(
            cb, bot, answer_text="Длительность обновлена"
        )

    @router.callback_query(F.data == ADMIN_DURATION_CUSTOM_CB)
    async def tracks_duration_custom(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if settings is None or cb.message is None:
            await safe_answer(
                cb, "Репозиторий настроек недоступен.", show_alert=True
            )
            return
        card = Card.from_message(bot, cb.message)
        await state.set_state(AdminStates.waiting_duration)
        await state.update_data(card=card_payload(card))
        await card.edit(
            "Отправьте максимальную длительность трека.\n"
            "Форматы: 4:30 или 270 (в секундах).",
            reply_markup=kb(
                [btn("❌ Отмена", callback_data=ADMIN_TRACKS_CB)]
            ),
        )
        await safe_answer(cb)

    @router.message(
        AdminStates.waiting_duration, F.chat.type == ChatType.PRIVATE
    )
    async def tracks_duration_input(
        message: Message, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_message(message, deps.users):
            return
        if message.text and message.text.startswith("/"):
            await state.clear()
            raise SkipHandler
        if settings is None:
            await state.clear()
            return
        data = await state.get_data()
        card = card_from_data(bot, data)
        chat_id = int(message.chat.id)
        duration_ms = parse_duration_ms(message.text or "")
        if duration_ms is None:
            prompt = (
                "Не понял длительность. Примеры: 4:30 или 270 "
                "(секунды)."
            )
            await edit_or_send_card(
                bot,
                chat_id,
                card,
                prompt,
                reply_markup=kb(
                    [btn("❌ Отмена", callback_data=ADMIN_TRACKS_CB)]
                ),
            )
            return
        await state.clear()
        await asyncio.to_thread(
            settings.set_max_track_duration_ms, duration_ms
        )
        logger.info(
            "Max track duration set to %sms by admin_id=%s",
            duration_ms,
            message.from_user.id if message.from_user else 0,
        )
        dash = await load_dashboard_state(deps)
        await edit_or_send_card(
            bot,
            chat_id,
            card,
            tracks_settings_text(dash),
            reply_markup=tracks_settings_markup(dash),
        )

    @router.callback_query(F.data == ADMIN_LIMIT_CUSTOM_CB)
    async def tracks_limit_custom(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if settings is None or cb.message is None:
            await safe_answer(
                cb, "Репозиторий настроек недоступен.", show_alert=True
            )
            return
        card = Card.from_message(bot, cb.message)
        await state.set_state(AdminStates.waiting_limit)
        await state.update_data(card=card_payload(card))
        await card.edit(
            "Отправьте новый лимит треков числом.\n"
            "0 — без ограничений.",
            reply_markup=kb(
                [btn("❌ Отмена", callback_data=ADMIN_TRACKS_CB)]
            ),
        )
        await safe_answer(cb)

    @router.message(
        AdminStates.waiting_limit, F.chat.type == ChatType.PRIVATE
    )
    async def tracks_limit_input(
        message: Message, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_message(message, deps.users):
            return
        if message.text and message.text.startswith("/"):
            await state.clear()
            raise SkipHandler
        if settings is None:
            await state.clear()
            return
        data = await state.get_data()
        card = card_from_data(bot, data)
        chat_id = int(message.chat.id)
        text = (message.text or "").strip()
        try:
            value = int(text)
            if value < 0:
                raise ValueError
        except ValueError:
            prompt = (
                "Не понял число. Отправьте целое число ≥ 0 "
                "(0 — без ограничений)."
            )
            await edit_or_send_card(
                bot,
                chat_id,
                card,
                prompt,
                reply_markup=kb(
                    [btn("❌ Отмена", callback_data=ADMIN_TRACKS_CB)]
                ),
            )
            return
        await state.clear()
        await asyncio.to_thread(settings.set_max_tracks_per_user, value)
        dash = await load_dashboard_state(deps)
        await edit_or_send_card(
            bot,
            chat_id,
            card,
            tracks_settings_text(dash),
            reply_markup=tracks_settings_markup(dash),
        )

    @router.callback_query(F.data == ADMIN_CLOSE_SET_CB)
    async def tracks_close_set_cb(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if settings is None or cb.message is None:
            await safe_answer(
                cb, "Репозиторий настроек недоступен.", show_alert=True
            )
            return
        card = Card.from_message(bot, cb.message)
        await state.set_state(AdminStates.waiting_close_time)
        await state.update_data(card=card_payload(card))
        await card.edit(
            "Отправьте время закрытия списка треков.\n"
            f"Часовой пояс: {esc(deps.timezone_name)}\n\n"
            "Форматы: HH:MM, YYYY-MM-DD HH:MM или ISO.",
            reply_markup=kb(
                [btn("❌ Отмена", callback_data=ADMIN_TRACKS_CB)]
            ),
        )
        await safe_answer(cb)

    @router.message(
        AdminStates.waiting_close_time, F.chat.type == ChatType.PRIVATE
    )
    async def tracks_close_input(
        message: Message, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_message(message, deps.users):
            return
        if message.text and message.text.startswith("/"):
            await state.clear()
            raise SkipHandler
        if settings is None:
            await state.clear()
            return
        data = await state.get_data()
        card = card_from_data(bot, data)
        chat_id = int(message.chat.id)
        now_utc = datetime.now(UTC)
        close_dt = parse_close_time(
            message.text or "",
            now_utc=now_utc,
            tz_name=deps.timezone_name,
        )
        if close_dt is None:
            prompt = (
                "Не понял время. Примеры: 23:00, 2026-12-20 23:00 "
                "или 2026-12-20T23:00:00Z."
            )
            await edit_or_send_card(
                bot,
                chat_id,
                card,
                prompt,
                reply_markup=kb(
                    [btn("❌ Отмена", callback_data=ADMIN_TRACKS_CB)]
                ),
            )
            return
        await state.clear()
        close_ts = int(close_dt.timestamp())
        if close_dt <= now_utc:
            await asyncio.to_thread(settings.set_tracks_close, None)
            dash = await load_dashboard_state(deps)
            await edit_or_send_card(
                bot,
                chat_id,
                card,
                tracks_settings_text(dash),
                reply_markup=tracks_settings_markup(dash),
            )
            return
        delta = int(close_ts - int(now_utc.timestamp()))
        await edit_or_send_card(
            bot,
            chat_id,
            card,
            "Подтвердите закрытие изменения треков:\n"
            f"Время: {local_time_html(close_ts)}\n"
            f"Наступит через: {fmt_delta(delta)}",
            reply_markup=tracks_close_confirm_kb(close_ts),
        )

    @router.callback_query(F.data == ADMIN_CLOSE_CLEAR_CB)
    async def tracks_close_clear_cb(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if settings is None:
            await safe_answer(
                cb, "Репозиторий настроек недоступен.", show_alert=True
            )
            return
        await state.clear()
        await asyncio.to_thread(settings.set_tracks_close, None)
        logger.info(
            "Tracks close cleared by admin_id=%s",
            cb.from_user.id if cb.from_user else 0,
        )
        await _show_tracks_card(cb, bot, answer_text="Закрытие отключено")

    @router.callback_query(F.data == "tracks:close:cancel")
    async def tracks_close_cancel(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        await state.clear()
        await _show_tracks_card(cb, bot, answer_text="Отменено")

    @router.callback_query(F.data.startswith("tracks:close:confirm:"))
    async def tracks_close_confirm(
        cb: CallbackQuery, state: FSMContext, bot: Bot
    ) -> None:
        if not await is_admin_callback(cb, deps.users):
            await safe_answer(cb, "Недостаточно прав", show_alert=True)
            return
        if settings is None:
            await safe_answer(cb, "Настройки недоступны", show_alert=True)
            return
        data = cb.data or ""
        try:
            close_ts = int(data.split(":", 3)[3])
        except Exception:
            await safe_answer(cb, "Неверные данные", show_alert=True)
            return
        now_ts = int(datetime.now(UTC).timestamp())
        if close_ts <= now_ts:
            await safe_answer(cb, "Это время уже прошло", show_alert=True)
            return
        await state.clear()
        await asyncio.to_thread(settings.set_tracks_close, close_ts)
        logger.info(
            "Tracks close time set close_ts=%s by admin_id=%s",
            close_ts,
            cb.from_user.id if cb.from_user else 0,
        )
        await _show_tracks_card(cb, bot, answer_text="Сохранено")
