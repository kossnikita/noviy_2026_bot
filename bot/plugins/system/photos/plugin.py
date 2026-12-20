from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.types import Message

from bot.context import BotContext, resolve_context
from bot.plugins.system.photos.dedup import PhotoDedupCache

_LOG = logging.getLogger("photos")


def _tmp_dir() -> Path:
    return Path(os.environ.get("BOT_TMP_DIR", "/tmp"))


def _photo_suffix(file_path: Optional[str]) -> str:
    value = str(file_path or "")
    if "." not in value:
        return ".jpg"
    suffix = "." + value.rsplit(".", 1)[-1]
    return suffix if len(suffix) <= 8 else ".jpg"


class Plugin:
    name = "photos"

    def __init__(self, ctx: Optional[BotContext] = None) -> None:
        self._ctx = resolve_context(ctx)
        self._photos = self._ctx.services.photos
        self._dedup = PhotoDedupCache()

    def register_user(self, router: Router) -> None:
        _LOG.info(
            "photos plugin: register_user called for router=%s",
            getattr(router, "name", None),
        )

    def register_group(self, router: Router) -> None:
        _LOG.info(
            "photos plugin: register_group called for router=%s",
            getattr(router, "name", None),
        )
        router.message.register(self._on_group_photo, F.photo)

    def register_admin(self, router: Router) -> None:
        return

    def user_menu_button(self):
        return None

    def admin_menu_button(self):
        return None

    async def _on_group_photo(self, message: Message, bot: Bot) -> None:
        chat = message.chat
        if chat is None or chat.type not in {
            ChatType.GROUP,
            ChatType.SUPERGROUP,
        }:
            return
        if not message.photo or message.from_user is None:
            return

        best = message.photo[-1]
        unique_id = str(getattr(best, "file_unique_id", "") or "").strip()
        if unique_id and self._dedup.is_seen(unique_id):
            _LOG.info(
                "photos plugin: duplicate file_unique_id=%s; skipping",
                unique_id,
            )
            return

        self._dedup.mark_inflight(unique_id)
        dst_path: Optional[Path] = None
        try:
            try:
                file = await bot.get_file(best.file_id)
            except Exception:
                _LOG.exception("Failed to get file for photo")
                return

            suffix = _photo_suffix(getattr(file, "file_path", None))
            base = unique_id or f"{int(chat.id)}_{int(message.message_id)}"
            filename = f"{base}{suffix}"
            dst_dir = _tmp_dir()
            dst_dir.mkdir(parents=True, exist_ok=True)
            dst_path = dst_dir / filename

            try:
                if file.file_path is None:
                    raise ValueError("Telegram did not return file_path")
                await bot.download_file(file.file_path, destination=dst_path)
            except Exception:
                _LOG.exception("Failed to download photo to %s", dst_path)
                return

            try:
                row = await asyncio.to_thread(
                    self._photos.save_upload_path,
                    dst_path,
                    filename,
                    int(message.from_user.id),
                )
                _LOG.info(
                    "photos plugin: saved photo name=%s id=%s",
                    getattr(row, "name", filename),
                    getattr(row, "id", None),
                )
                self._dedup.mark_processed(unique_id)
            except Exception:
                _LOG.exception("Failed to save photo %s", filename)
        finally:
            self._dedup.unmark_inflight(unique_id)
            if dst_path is not None:
                try:
                    dst_path.unlink(missing_ok=True)
                except Exception:
                    _LOG.exception("Failed to remove temp photo %s", dst_path)
