from __future__ import annotations

import logging
from typing import Any, Optional

from aiogram import Bot
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardMarkup

from bot.plugins.system.tracks.deps import TracksDeps
from bot.plugins.system.tracks.ui import (
    WAIT_QUERY_TIMEOUT_S,
    navigate_keyboard,
)
from bot.ui import Card, send_card

_LOG = logging.getLogger("tracks")


def card_payload(card: Card) -> dict[str, int]:
    return {"chat_id": card.chat_id, "message_id": card.message_id}


def card_from_data(bot: Bot, data: dict[str, Any] | None) -> Optional[Card]:
    raw = (data or {}).get("card")
    if not isinstance(raw, dict):
        return None
    chat_id = raw.get("chat_id")
    message_id = raw.get("message_id")
    if chat_id is None or message_id is None:
        return None
    try:
        return Card(bot=bot, chat_id=int(chat_id), message_id=int(message_id))
    except (TypeError, ValueError):
        return None


async def edit_or_send(
    bot: Bot,
    chat_id: int,
    card: Optional[Card],
    text: str,
    *,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> Card:
    if card is not None and card.chat_id == int(chat_id):
        if await card.edit(text, reply_markup=reply_markup):
            return card
    return await send_card(
        bot, chat_id, text, reply_markup=reply_markup
    )


def timeout_expired_text() -> str:
    return (
        "⏳ Время ожидания истекло.\n"
        "Нажмите «Добавить трек», чтобы начать заново."
    )


def timeout_expired_keyboard() -> InlineKeyboardMarkup:
    return navigate_keyboard()


def arm_card_timeout(
    *,
    deps: TracksDeps,
    state: FSMContext,
    bot: Bot,
    chat_id: int,
    user_id: int,
    card: Optional[Card],
    expected_state: str | None,
    timeout_s: int,
) -> None:
    key = (int(chat_id), int(user_id))

    async def _on_expire() -> None:
        if card is None:
            return
        await card.edit(
            timeout_expired_text(),
            reply_markup=timeout_expired_keyboard(),
        )

    deps.timeouts.cancel(key)
    try:
        deps.timeouts.arm(
            key=key,
            state=state,
            expected_state=expected_state,
            timeout_s=timeout_s,
            on_expire=_on_expire,
        )
    except Exception:
        _LOG.exception("Failed to arm tracks timeout")


def arm_query_timeout(
    *,
    deps: TracksDeps,
    state: FSMContext,
    bot: Bot,
    chat_id: int,
    user_id: int,
    card: Optional[Card],
) -> None:
    from bot.plugins.system.tracks.states import TrackStates

    arm_card_timeout(
        deps=deps,
        state=state,
        bot=bot,
        chat_id=chat_id,
        user_id=user_id,
        card=card,
        expected_state=TrackStates.waiting_query.state,
        timeout_s=WAIT_QUERY_TIMEOUT_S,
    )


__all__ = [
    "arm_card_timeout",
    "arm_query_timeout",
    "card_from_data",
    "card_payload",
    "edit_or_send",
    "timeout_expired_keyboard",
    "timeout_expired_text",
]
