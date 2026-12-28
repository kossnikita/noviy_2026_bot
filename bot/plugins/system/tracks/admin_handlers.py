from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Optional

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.ui import esc, esc_attr, local_time_html
from core.constants import SettingKey
from core.services import (
    AdminService,
    AdminTrackPage,
    SettingsService,
    UserService,
)

_LOG = logging.getLogger("tracks.admin")


def _dt_ts(value: Optional[datetime]) -> Optional[int]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return int(value.timestamp())


def _build_tracks_list(page: AdminTrackPage) -> list[str]:
    rows = page.items
    if not rows:
        return ["🎵 <b>Список треков</b>\n\nТреков пока нет."]

    blocks: list[str] = []
    for index, row in enumerate(rows, start=1):
        artist = esc(row.artist or "—")
        name = esc(row.name or "—")
        title = f"{artist} — {name}"
        if row.url:
            title = f'<a href="{esc_attr(row.url)}">{title}</a>'
        author = esc(row.author_label)
        ts = _dt_ts(row.added_at)
        when = local_time_html(ts) if ts is not None else "—"
        blocks.append(f"{index}. {title}\n   👤 {author} · 🕒 {when}")

    header = f"🎵 <b>Список треков</b> — всего: {page.total}"
    chunks: list[str] = []
    current = header
    for block in blocks:
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) > 3800 and current:
            chunks.append(current)
            current = block
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def register_admin_handlers(
    router: Router,
    *,
    settings: SettingsService,
    fallback_max_tracks: int,
    admin: AdminService,
    users: Optional[UserService] = None,
) -> None:
    async def _is_admin(message: Message) -> bool:
        if message.from_user is None or users is None:
            return False
        try:
            return await asyncio.to_thread(
                users.is_admin, int(message.from_user.id)
            )
        except Exception:
            _LOG.exception("Failed to check admin flag")
            return False

    @router.message(
        Command("tracks_limit"), F.chat.type == ChatType.PRIVATE
    )
    async def tracks_limit(message: Message, state: FSMContext) -> None:
        if not await _is_admin(message):
            return
        await state.clear()
        if not message.text:
            return

        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            raw = await asyncio.to_thread(
                settings.get, SettingKey.MAX_TRACKS_PER_USER.value, ""
            )
            if raw == "0":
                cur = "без ограничений"
            elif raw:
                cur = raw
            else:
                cur = str(fallback_max_tracks)
            await message.answer(
                "Использование: /tracks_limit &lt;число&gt;\n"
                "0 — без ограничений на пользователя\n\n"
                f"Текущее значение: {cur}"
            )
            return

        raw = parts[1].strip()
        try:
            n = int(raw)
        except Exception:
            await message.answer("Не понял число. Пример: /tracks_limit 5")
            return
        if n < 0:
            await message.answer("Значение не может быть отрицательным.")
            return

        await asyncio.to_thread(
            settings.set_max_tracks_per_user, n
        )
        if n == 0:
            await message.answer(
                "Готово. Теперь лимита треков на пользователя нет."
            )
        else:
            await message.answer(
                f"Готово. Лимит треков на пользователя: {n}"
            )
        _LOG.info(
            "Tracks limit set to %s by admin_id=%s",
            n,
            message.from_user.id if message.from_user else 0,
        )

    @router.message(
        Command("tracks_list"), F.chat.type == ChatType.PRIVATE
    )
    async def tracks_list(message: Message, state: FSMContext) -> None:
        if not await _is_admin(message):
            return
        await state.clear()
        page = await asyncio.to_thread(
            admin.list_tracks, limit=10000, offset=0, order="asc"
        )
        chunks = _build_tracks_list(page)
        for chunk in chunks:
            await message.answer(
                chunk, link_preview_options=None
            )
        _LOG.info(
            "Tracks list requested by admin_id=%s chunks=%s",
            message.from_user.id if message.from_user else 0,
            len(chunks),
        )
