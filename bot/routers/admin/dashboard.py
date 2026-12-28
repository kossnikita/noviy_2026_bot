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
    AdminService,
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
    admin: AdminService
    timezone_name: str = "UTC"
    fallback_max_tracks: int = 0
    mini_app_url: str = ""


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
    overview = await asyncio.to_thread(
        deps.admin.overview,
        fallback_max_tracks=deps.fallback_max_tracks,
        now_ts=int(time.time()),
    )
    track_settings = overview.track_settings
    return {
        "user_count": overview.user_count,
        "group_count": overview.group_count,
        "allow_new": "1" if overview.allow_new_users else "0",
        "guest_features_enabled": (
            "1" if overview.guest_features_enabled else "0"
        ),
        "max_tracks": track_settings.max_tracks_per_user,
        "max_duration_ms": track_settings.max_track_duration_ms,
        "close_ts": track_settings.tracks_close_at_ts,
        "closed": track_settings.tracks_closed,
        "accepting_enabled": track_settings.tracks_accepting_enabled,
        "settings_available": overview.settings_available,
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
                "Приём новых треков: "
                + (
                    "приостановлен"
                    if not state.get("accepting_enabled", True)
                    else "открыт"
                ),
                "Закрытие треков: "
                f"{_close_text(state.get('close_ts'), bool(state.get('closed')))}",
            ]
        )
    else:
        lines.append("Настройки недоступны.")
    return "\n".join(lines)


def dashboard_keyboard(mini_app_url: str = "") -> InlineKeyboardMarkup:
    return build_admin_menu_keyboard(mini_app_url=mini_app_url)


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
