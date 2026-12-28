from __future__ import annotations

from typing import Any

from aiogram.types import InlineKeyboardMarkup

from bot.plugins.loader import registry
from bot.ui import btn, kb

ADMIN_MENU_CB = "admin:menu"
ADMIN_REFRESH_CB = "admin:refresh"
ADMIN_TOGGLE_USERS_CB = "admin:toggle_users"
ADMIN_TOGGLE_GUEST_FEATURES_CB = "admin:toggle_guest_features"
ADMIN_TOGGLE_MEDIA_CB = "admin:toggle_media"
ADMIN_TRACKS_CB = "admin:tracks"
ADMIN_LIMIT_SET_PREFIX = "admin:limit:set:"
ADMIN_LIMIT_CUSTOM_CB = "admin:limit:custom"
ADMIN_DURATION_SET_PREFIX = "admin:duration:set:"
ADMIN_DURATION_CUSTOM_CB = "admin:duration:custom"
ADMIN_CLOSE_SET_CB = "admin:close:set"
ADMIN_CLOSE_CLEAR_CB = "admin:close:clear"
ADMIN_BLACKLIST_CB = "admin:blacklist"
ADMIN_BL_ASK_PREFIX = "admin:bl:ask:"
ADMIN_BL_DELOK_PREFIX = "admin:bl:delok:"
ADMIN_ANNOUNCE_CB = "admin:announce"
ADMIN_ANNOUNCE_CONFIRM_CB = "admin:announce:confirm"
ADMIN_ANNOUNCE_RETRY_CB = "admin:announce:retry"
ADMIN_ANNOUNCE_CANCEL_CB = "admin:announce:cancel"


def _plugin_rows() -> list[list]:
    rows = []
    seen: set[str] = set()
    for entry in registry.admin_menu_entries():
        if not entry:
            continue
        text, callback = entry
        if not text or not callback or callback in seen:
            continue
        seen.add(callback)
        rows.append([btn(text, callback_data=callback)])
    return rows


def build_admin_menu_keyboard(
    mini_app_url: str = "",
) -> InlineKeyboardMarkup:
    rows: list[list] = []
    if (mini_app_url or "").strip():
        rows.append(
            [
                btn(
                    "🖥 Открыть Mini App",
                    web_app=mini_app_url.strip(),
                    style="primary",
                )
            ]
        )
    rows.append(
        [
            btn(
                "🔄 Обновить",
                callback_data=ADMIN_REFRESH_CB,
                style="primary",
            ),
            btn("📢 Рассылка", callback_data=ADMIN_ANNOUNCE_CB),
        ]
    )
    rows.extend(_plugin_rows())
    rows.append(
        [btn("👥 Приём новых: вкл/выкл", callback_data=ADMIN_TOGGLE_USERS_CB)]
    )
    rows.append(
        [
            btn(
                "💬 Гостевые команды и медиа: вкл/выкл",
                callback_data=ADMIN_TOGGLE_GUEST_FEATURES_CB,
            )
        ]
    )
    rows.append(
        [btn("📋 Чёрный список", callback_data=ADMIN_BLACKLIST_CB)]
    )
    return kb(*rows)


def _duration_label(ms: int) -> str:
    total_seconds = max(0, int(ms)) // 1000
    return f"{total_seconds // 60}:{total_seconds % 60:02d}"


def tracks_settings_keyboard(state: dict[str, Any]) -> InlineKeyboardMarkup:
    max_tracks = int(state.get("max_tracks") or 0)
    close_ts = state.get("close_ts")
    max_duration_ms = int(state.get("max_duration_ms") or 0)

    preset_values = (0, 1, 3, 5)
    preset_row = []
    for value in preset_values:
        label = "Без лимита" if value == 0 else str(value)
        preset_row.append(
            btn(
                label,
                callback_data=f"{ADMIN_LIMIT_SET_PREFIX}{value}",
                style="primary" if max_tracks == value else None,
            )
        )
    second_row = [
        btn(
            "10",
            callback_data=f"{ADMIN_LIMIT_SET_PREFIX}10",
            style="primary" if max_tracks == 10 else None,
        ),
        btn("✏️ Свой лимит", callback_data=ADMIN_LIMIT_CUSTOM_CB),
    ]

    duration_presets = (180, 240, 270, 300)
    duration_preset_row = []
    for value in duration_presets:
        duration_preset_row.append(
            btn(
                _duration_label(value * 1000),
                callback_data=f"{ADMIN_DURATION_SET_PREFIX}{value}",
                style=(
                    "primary"
                    if max_duration_ms == value * 1000
                    else None
                ),
            )
        )
    duration_custom_row = [
        btn(
            f"✏️ Своя длительность ({_duration_label(max_duration_ms)})"
            if max_duration_ms > 0
            else "✏️ Своя длительность",
            callback_data=ADMIN_DURATION_CUSTOM_CB,
        )
    ]

    if close_ts is not None:
        close_row = [
            btn(
                "⏰ Изменить время",
                callback_data=ADMIN_CLOSE_SET_CB,
            ),
            btn(
                "🔓 Открыть сейчас",
                callback_data=ADMIN_CLOSE_CLEAR_CB,
                style="success",
            ),
        ]
    else:
        close_row = [
            btn("⏰ Задать время закрытия", callback_data=ADMIN_CLOSE_SET_CB)
        ]

    return kb(
        preset_row,
        second_row,
        duration_preset_row,
        duration_custom_row,
        close_row,
        [btn("⬅️ В админ-панель", callback_data=ADMIN_MENU_CB)],
    )


def tracks_close_confirm_kb(close_ts: int) -> InlineKeyboardMarkup:
    return kb(
        [
            btn(
                "✅ Подтвердить",
                callback_data=f"tracks:close:confirm:{close_ts}",
                style="success",
            ),
            btn(
                "❌ Отмена",
                callback_data="tracks:close:cancel",
                style="danger",
            ),
        ]
    )


_tracks_close_confirm_kb = tracks_close_confirm_kb
