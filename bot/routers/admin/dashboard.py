from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Optional

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup

from bot.routers.admin.keyboards import (
    ADMIN_MENU_CB,
    build_admin_menu_keyboard,
    tracks_settings_keyboard,
)
from bot.ui import Card, btn, kb, local_time_html, send_card
from core.constants import DEFAULT_MAX_TRACK_DURATION_MS
from core.services import (
    BlacklistService,
    ChatService,
    SettingsService,
    UserService,
)


@dataclass(frozen=True)
class AdminDeps:
    users: UserService
    chats: ChatService
    settings: Optional[SettingsService]
    blacklist: Optional[BlacklistService]
    admin_id: int
    timezone_name: str = "UTC"
    fallback_max_tracks: int = 0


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
        return Card(bot, int(chat_id), int(message_id))
    except (TypeError, ValueError):
        return None


async def edit_or_send_card(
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
    return await send_card(bot, chat_id, text, reply_markup=reply_markup)


async def load_dashboard_state(deps: AdminDeps) -> dict[str, Any]:
    user_count = await asyncio.to_thread(deps.users.count)
    group_count = await asyncio.to_thread(deps.chats.count)
    allow_new = "1"
    guest_features_enabled = "1"
    max_tracks = int(deps.fallback_max_tracks)
    max_duration_ms = int(DEFAULT_MAX_TRACK_DURATION_MS)
    close_ts: Optional[int] = None
    if deps.settings is not None:
        raw_allow = await asyncio.to_thread(
            deps.settings.get, "allow_new_users", "1"
        )
        allow_new = "1" if str(raw_allow or "1") == "1" else "0"
        guest_features_enabled = (
            "1"
            if await asyncio.to_thread(
                deps.settings.is_guest_features_enabled
            )
            else "0"
        )
        max_tracks = await asyncio.to_thread(
            deps.settings.get_max_tracks_per_user,
            deps.fallback_max_tracks,
        )
        max_duration_ms = await asyncio.to_thread(
            deps.settings.get_max_track_duration_ms,
            DEFAULT_MAX_TRACK_DURATION_MS,
        )
        close_ts, _announced = await asyncio.to_thread(
            deps.settings.get_tracks_close_state
        )
    now_ts = int(time.time())
    closed = close_ts is not None and now_ts >= int(close_ts)
    return {
        "user_count": user_count,
        "group_count": group_count,
        "allow_new": allow_new,
        "guest_features_enabled": guest_features_enabled,
        "max_tracks": max_tracks,
        "max_duration_ms": max_duration_ms,
        "close_ts": close_ts,
        "closed": closed,
        "settings_available": deps.settings is not None,
    }


def _limit_text(max_tracks: int) -> str:
    return "без ограничений" if max_tracks == 0 else str(max_tracks)


def _close_text(close_ts: Optional[int], closed: bool) -> str:
    if close_ts is None:
        return "не задано"
    localized = local_time_html(int(close_ts))
    return f"закрыто ({localized})" if closed else f"будет закрыто {localized}"


def dashboard_text(state: dict[str, Any]) -> str:
    lines = [
        "🛠 <b>Админ-панель</b>",
        f"Пользователей: {state['user_count']}",
        f"Групп: {state['group_count']}",
        "",
    ]
    if state.get("settings_available"):
        allow_label = (
            "включён" if state.get("allow_new") == "1" else "выключен"
        )
        guest_label = (
            "включены"
            if state.get("guest_features_enabled") == "1"
            else "выключены"
        )
        lines.extend(
            [
                f"Приём новых: {allow_label}",
                f"Гостевые команды и медиа: {guest_label}",
                f"Лимит треков: {_limit_text(int(state['max_tracks']))}",
                "Закрытие треков: "
                f"{_close_text(state.get('close_ts'), bool(state.get('closed')))}",
            ]
        )
    else:
        lines.append("Настройки недоступны.")
    return "\n".join(lines)


def dashboard_keyboard() -> InlineKeyboardMarkup:
    return build_admin_menu_keyboard()


def _duration_text(ms: int) -> str:
    total_seconds = max(0, int(ms)) // 1000
    return f"{total_seconds // 60}:{total_seconds % 60:02d}"


def tracks_settings_text(state: dict[str, Any]) -> str:
    duration_ms = int(
        state.get("max_duration_ms") or DEFAULT_MAX_TRACK_DURATION_MS
    )
    return "\n".join(
        [
            "🎵 <b>Настройки треков</b>",
            "",
            f"Лимит на пользователя: {_limit_text(int(state['max_tracks']))}",
            f"Макс. длительность трека: {_duration_text(duration_ms)}",
            "Закрытие списка: "
            f"{_close_text(state.get('close_ts'), bool(state.get('closed')))}",
            "",
            "Выберите лимит, длительность или задайте время закрытия.",
        ]
    )


def tracks_settings_markup(state: dict[str, Any]) -> InlineKeyboardMarkup:
    return tracks_settings_keyboard(state)


def admin_back_keyboard() -> InlineKeyboardMarkup:
    return kb(
        [btn("⬅️ В админ-панель", callback_data=ADMIN_MENU_CB)]
    )
