from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

TRACKS_MENU_CB = "tracks:menu"
TRACKS_ADMIN_CB = "tracks:admin"
WAIT_QUERY_TIMEOUT_S = 180
WAIT_CONFIRM_TIMEOUT_S = 180


def closed_text(close_ts: int | None = None) -> str:
    return "Список треков закрыт для изменений.\n"


def confirm_keyboard(spotify_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Да, добавить",
                    callback_data=f"track:add:{spotify_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Нет", callback_data="track:cancel"
                ),
            ]
        ]
    )


def delete_keyboard(spotify_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🗑 Удалить",
                    callback_data=f"track:del:{spotify_id}",
                )
            ]
        ]
    )
