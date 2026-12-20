from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from bot.plugins.loader import registry


def build_admin_menu_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=text, callback_data=cb)]
        for text, cb in registry.admin_menu_entries()
    ]
    if not rows:
        rows = [
            [
                InlineKeyboardButton(
                    text="Нет модулей админки", callback_data="noop"
                )
            ]
        ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def tracks_close_confirm_kb(close_ts: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Подтвердить",
                    callback_data=f"tracks:close:confirm:{close_ts}",
                ),
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data="tracks:close:cancel",
                ),
            ]
        ]
    )


_tracks_close_confirm_kb = tracks_close_confirm_kb
