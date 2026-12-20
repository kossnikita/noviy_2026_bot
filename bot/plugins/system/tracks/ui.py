from __future__ import annotations

from typing import Any

from aiogram.types import InlineKeyboardMarkup

from bot.ui import btn, esc, esc_attr, kb, local_time_html

TRACKS_MENU_CB = "tracks:menu"
TRACKS_MY_CB = "tracks:my"
TRACKS_ADMIN_CB = "tracks:admin"
TRACKS_PICK_PREFIX = "track:pick:"
TRACKS_ADD_PREFIX = "track:add:"
TRACKS_CANCEL_CB = "track:cancel"
TRACKS_DELASK_PREFIX = "track:delask:"
TRACKS_DELOK_PREFIX = "track:delok:"
WAIT_QUERY_TIMEOUT_S = 180
WAIT_CONFIRM_TIMEOUT_S = 180
MY_TRACKS_PAGE_SIZE = 5


def closed_text(close_ts: int | None = None) -> str:
    if close_ts:
        return (
            "🔒 <b>Список треков закрыт для изменений.</b>\n"
            f"Закрыт: {local_time_html(close_ts)}"
        )
    return "🔒 <b>Список треков закрыт для изменений.</b>"


def format_duration(ms: int) -> str:
    total_seconds = max(0, int(ms or 0)) // 1000
    minutes = total_seconds // 60
    seconds = total_seconds % 60
    return f"{minutes}:{seconds:02d}"


def short_text(value: object, limit: int = 38) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def busy_keyboard(label: str = "Подождите…") -> InlineKeyboardMarkup:
    return kb(
        [
            btn(
                label,
                callback_data="track:busy",
                disabled=True,
            )
        ]
    )


def prompt_keyboard() -> InlineKeyboardMarkup:
    return kb(
        [btn("❌ Отмена", callback_data=TRACKS_CANCEL_CB)]
    )


def candidates_keyboard(
    token: str, candidates: list[dict[str, Any]]
) -> InlineKeyboardMarkup:
    rows = []
    for index, candidate in enumerate(candidates):
        label = (
            f"{index + 1}. {candidate.get('artist') or '—'} — "
            f"{candidate.get('name') or '—'}"
        )
        rows.append(
            [
                btn(
                    short_text(label, 48),
                    callback_data=f"{TRACKS_PICK_PREFIX}{token}:{index}",
                )
            ]
        )
    rows.append([btn("❌ Отмена", callback_data=TRACKS_CANCEL_CB)])
    return kb(*rows)


def confirm_keyboard(token: str) -> InlineKeyboardMarkup:
    return kb(
        [
            btn(
                "✅ Добавить",
                callback_data=f"{TRACKS_ADD_PREFIX}{token}",
                style="success",
            ),
            btn("🔄 Выбрать другой", callback_data=TRACKS_MENU_CB),
        ],
        [btn("❌ Отмена", callback_data=TRACKS_CANCEL_CB)],
    )


def navigate_keyboard() -> InlineKeyboardMarkup:
    return kb(
        [
            btn(
                "🎵 Добавить трек",
                callback_data=TRACKS_MENU_CB,
                style="primary",
            ),
            btn("📋 Мои треки", callback_data=TRACKS_MY_CB),
        ]
    )


def result_keyboard(
    *, can_add_more: bool = True, show_my_tracks: bool = True
) -> InlineKeyboardMarkup:
    rows = []
    action_row = []
    if can_add_more:
        action_row.append(
            btn(
                "➕ Добавить ещё",
                callback_data=TRACKS_MENU_CB,
                style="primary",
            )
        )
    if show_my_tracks:
        action_row.append(
            btn("📋 Мои треки", callback_data=TRACKS_MY_CB)
        )
    if action_row:
        rows.append(action_row)
    return kb(*rows)


def candidates_text(candidates: list[dict[str, Any]]) -> str:
    lines = ["🔎 <b>Нашёл варианты:</b>", ""]
    for index, candidate in enumerate(candidates, start=1):
        line = (
            f"{index}. <b>{esc(candidate.get('artist') or '—')}</b> — "
            f"{esc(candidate.get('name') or '—')}"
        )
        duration_ms = int(candidate.get("duration_ms") or 0)
        if duration_ms > 0:
            line += f" <i>({format_duration(duration_ms)})</i>"
        lines.append(line)
    lines.extend(["", "Выберите нужный трек."])
    return "\n".join(lines)


def confirm_text(candidate: dict[str, Any]) -> str:
    lines = [
        "Проверьте трек:",
        "",
        f"<b>{esc(candidate.get('artist') or '—')}</b> — "
        f"<b>{esc(candidate.get('name') or '—')}</b>",
    ]
    duration_ms = int(candidate.get("duration_ms") or 0)
    if duration_ms > 0:
        lines.append(f"Длительность: {format_duration(duration_ms)}")
    url = candidate.get("url")
    if url:
        lines.append(
            f'<a href="{esc_attr(url)}">Открыть в Spotify</a>'
        )
    lines.extend(["", "Добавить его в общий список?"])
    return "\n".join(lines)


def my_tracks_text(
    *,
    rows: list[Any],
    total: int,
    max_tracks: int,
    page: int,
    pages: int,
    closed: bool,
    close_ts: int | None,
) -> str:
    if total == 0:
        text = "У вас пока нет добавленных треков."
        if not closed:
            text += "\n\nДобавьте первый трек командой /track."
        if closed and close_ts:
            text += "\n\n" + closed_text(close_ts)
        return text

    lines = ["<b>Ваши треки</b>"]
    if max_tracks == 0:
        lines.append(f"Без лимита · всего: {total}")
    else:
        lines.append(f"Лимит: {max_tracks} · добавлено: {total}")
    if pages > 1:
        lines.append(f"Страница {page + 1} из {pages}")
    if closed and close_ts:
        lines.append(f"🔒 Список закрыт: {local_time_html(close_ts)}")
    elif close_ts:
        lines.append(f"Закроется: {local_time_html(close_ts)}")
    lines.append("")

    page_size = MY_TRACKS_PAGE_SIZE
    start = page * page_size
    for offset, row in enumerate(rows, start=1):
        number = start + offset
        artist = esc(getattr(row, "artist", "") or "—")
        name = esc(getattr(row, "name", "") or "—")
        url = getattr(row, "url", None)
        if url:
            line = f'{number}. <a href="{esc_attr(url)}">{artist} — {name}</a>'
        else:
            line = f"{number}. {artist} — {name}"
        lines.append(line)
    return "\n".join(lines)


def my_tracks_keyboard(
    *,
    rows: list[Any],
    page: int,
    pages: int,
    max_tracks: int,
    total: int,
    closed: bool,
) -> InlineKeyboardMarkup:
    keyboard_rows = []
    if rows and not closed:
        start = page * MY_TRACKS_PAGE_SIZE
        for offset, row in enumerate(rows, start=1):
            label = (
                f"{start + offset}. "
                f"{getattr(row, 'artist', '') or '—'} — "
                f"{getattr(row, 'name', '') or '—'}"
            )
            keyboard_rows.append(
                [
                    btn(
                        f"🗑 Удалить: {short_text(label, 38)}",
                        callback_data=(
                            f"{TRACKS_DELASK_PREFIX}{page}:"
                            f"{row.spotify_id}"
                        ),
                        style="danger",
                    )
                ]
            )

    nav_row = []
    if page > 0:
        nav_row.append(
            btn("‹ Назад", callback_data=f"{TRACKS_MY_CB}:{page - 1}")
        )
    if page + 1 < pages:
        nav_row.append(
            btn("Вперёд ›", callback_data=f"{TRACKS_MY_CB}:{page + 1}")
        )
    if nav_row:
        keyboard_rows.append(nav_row)

    action_row = []
    can_add = not closed and (max_tracks == 0 or total < max_tracks)
    if can_add:
        action_row.append(
            btn(
                "➕ Добавить трек",
                callback_data=TRACKS_MENU_CB,
                style="primary",
            )
        )
    action_row.append(
        btn("🔄 Обновить", callback_data=f"{TRACKS_MY_CB}:{page}")
    )
    keyboard_rows.append(action_row)
    return kb(*keyboard_rows)


def delete_confirm_keyboard(
    page: int, spotify_id: str
) -> InlineKeyboardMarkup:
    return kb(
        [
            btn(
                "🗑 Удалить",
                callback_data=(
                    f"{TRACKS_DELOK_PREFIX}{page}:{spotify_id}"
                ),
                style="danger",
            ),
            btn(
                "↩️ Назад",
                callback_data=f"{TRACKS_MY_CB}:{page}",
                style="primary",
            ),
        ]
    )


def delete_confirm_text(row: Any) -> str:
    return (
        "Удалить этот трек?\n\n"
        f"<b>{esc(getattr(row, 'artist', '') or '—')}</b> — "
        f"<b>{esc(getattr(row, 'name', '') or '—')}</b>"
    )


def delete_keyboard(spotify_id: str) -> InlineKeyboardMarkup:
    # Backward-compatible helper for older imports.
    return kb(
        [
            btn(
                "🗑 Удалить",
                callback_data=f"track:del:{spotify_id}",
                style="danger",
            )
        ]
    )
