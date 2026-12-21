from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.types import Message, ReactionTypeEmoji

from bot.context import BotContext, resolve_context
from core.services import MediaImportItem, MediaImportResult, display_name

_LOG = logging.getLogger("photos")

_SUCCESS_EMOJI = "🔥"
_ERROR_EMOJI = "❌"
_SUCCESS_FALLBACKS = ("🔥", "👍", "❤", "✅", "👌")
_ERROR_FALLBACKS = ("❌", "😕", "👎", "😢", "⚠")


def _available_emojis(chat) -> list[str]:
    reactions = getattr(chat, "available_reactions", None) or []
    emojis: list[str] = []
    for reaction in reactions:
        emoji = getattr(reaction, "emoji", None)
        if emoji:
            emojis.append(str(emoji))
    return emojis


def _choose_emoji(
    chat,
    preferred: str,
    fallbacks: tuple[str, ...],
    *,
    exclude: Optional[str] = None,
) -> str:
    available = _available_emojis(chat)
    if not available:
        return preferred if preferred != exclude else next(
            (e for e in fallbacks if e != exclude), preferred
        )
    candidates = (preferred, *fallbacks)
    for emoji in candidates:
        if emoji in available and emoji != exclude:
            return emoji
    for emoji in available:
        if emoji != exclude:
            return emoji
    return preferred


async def _react(bot: Bot, message: Message, emoji: str) -> None:
    try:
        await bot.set_message_reaction(
            chat_id=int(message.chat.id),
            message_id=int(message.message_id),
            reaction=[ReactionTypeEmoji(emoji=emoji)],
        )
    except Exception as e:
        _LOG.warning(
            "Failed to set photo reaction chat_id=%s message_id=%s emoji=%s: %s",
            message.chat.id,
            message.message_id,
            emoji,
            e,
        )


def _as_float(value) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class _PendingMedia:
    bot: Bot
    message: Message
    chat_id: int
    message_id: int
    user_id: int
    file_id: str
    file_unique_id: str
    media_type: str
    caption: Optional[str]
    message_date: Optional[datetime]
    media_group_id: Optional[str]
    width: Optional[int] = None
    height: Optional[int] = None
    duration: Optional[float] = None
    author_name: Optional[str] = None
    author_username: Optional[str] = None


def _extract_pending(
    message: Message, bot: Bot
) -> Optional[_PendingMedia]:
    chat = message.chat
    if chat is None or chat.type not in {
        ChatType.GROUP,
        ChatType.SUPERGROUP,
    }:
        return None
    user = message.from_user
    if user is None:
        return None
    if message.sticker or message.voice or message.animation:
        return None

    width: Optional[int] = None
    height: Optional[int] = None
    duration: Optional[float] = None
    if message.photo:
        media = message.photo[-1]
        media_type = "photo"
        width = getattr(media, "width", None)
        height = getattr(media, "height", None)
    elif message.video:
        media = message.video
        media_type = "video"
        width = getattr(media, "width", None)
        height = getattr(media, "height", None)
        duration = _as_float(getattr(media, "duration", None))
    elif message.video_note:
        media = message.video_note
        media_type = "video_note"
        length = getattr(media, "length", None)
        width = length
        height = length
        duration = _as_float(getattr(media, "duration", None))
    elif message.document is not None:
        mime_type = str(
            getattr(message.document, "mime_type", None) or ""
        ).lower()
        if not mime_type.startswith("video/"):
            return None
        media = message.document
        media_type = "video"
    else:
        return None

    username = getattr(user, "username", None)
    return _PendingMedia(
        bot=bot,
        message=message,
        chat_id=int(chat.id),
        message_id=int(message.message_id),
        user_id=int(user.id),
        file_id=str(getattr(media, "file_id", "") or ""),
        file_unique_id=str(getattr(media, "file_unique_id", "") or ""),
        media_type=media_type,
        caption=message.caption,
        message_date=message.date,
        media_group_id=message.media_group_id,
        width=width,
        height=height,
        duration=duration,
        author_name=display_name(
            getattr(user, "first_name", None),
            getattr(user, "last_name", None),
            username,
            int(user.id),
        ),
        author_username=username,
    )


class Plugin:
    name = "photos"

    def __init__(self, ctx: Optional[BotContext] = None) -> None:
        self._ctx = resolve_context(ctx)
        self._photos = self._ctx.services.photos
        self._album_debounce = 1.0
        self._albums: dict[tuple[int, str], list[_PendingMedia]] = {}
        self._album_timers: dict[tuple[int, str], asyncio.Task] = {}
        self._tasks: set[asyncio.Task] = set()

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
        router.message.register(
            self._on_group_media,
            F.photo | F.video | F.video_note | F.document,
        )

    def register_admin(self, router: Router) -> None:
        return

    def user_menu_button(self):
        return None

    def admin_menu_button(self):
        return None

    async def _on_group_photo(
        self, message: Message, bot: Bot
    ) -> None:
        await self._on_group_media(message, bot)

    async def _is_guest_features_enabled(self) -> bool:
        try:
            return bool(
                await asyncio.to_thread(
                    self._ctx.services.settings.is_guest_features_enabled
                )
            )
        except Exception:
            _LOG.exception("Failed to read guest_features_enabled setting")
            return True

    async def _on_group_media(
        self, message: Message, bot: Bot
    ) -> None:
        if not await self._is_guest_features_enabled():
            return
        pending = _extract_pending(message, bot)
        if pending is None:
            return
        if not pending.media_group_id:
            await self._process_batch([pending])
            return

        key = (pending.chat_id, str(pending.media_group_id))
        self._albums.setdefault(key, []).append(pending)
        old_timer = self._album_timers.get(key)
        if old_timer is not None and not old_timer.done():
            old_timer.cancel()
        task = asyncio.create_task(
            self._debounce_album(key),
            name=f"photos-album-{pending.chat_id}-{pending.media_group_id}",
        )
        self._album_timers[key] = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _debounce_album(self, key: tuple[int, str]) -> None:
        try:
            await asyncio.sleep(float(self._album_debounce))
        except asyncio.CancelledError:
            return
        await self._flush_album(key)

    async def _flush_album(self, key: tuple[int, str]) -> None:
        current = asyncio.current_task()
        if self._album_timers.get(key) is current:
            self._album_timers.pop(key, None)
        pending = self._albums.pop(key, [])
        if not pending:
            return
        await self._process_batch(pending)

    async def flush_pending(self) -> None:
        for key in list(self._albums.keys()):
            timer = self._album_timers.pop(key, None)
            if (
                timer is not None
                and not timer.done()
                and timer is not asyncio.current_task()
            ):
                timer.cancel()
            await self._flush_album(key)

    def _error_result_for(
        self,
        pending: _PendingMedia,
        error: str,
    ) -> MediaImportResult:
        return MediaImportResult(
            created=False,
            photo=None,
            error=error,
            message_id=pending.message_id,
            file_unique_id=pending.file_unique_id or None,
            media_type=pending.media_type,
        )

    async def _resolve_import_item(
        self, pending: _PendingMedia
    ) -> tuple[Optional[MediaImportItem], Optional[MediaImportResult]]:
        if not pending.file_id:
            _LOG.warning(
                "Media message has no file_id message_id=%s",
                pending.message_id,
            )
            return None, self._error_result_for(
                pending, "message has no file_id"
            )
        try:
            file = await pending.bot.get_file(pending.file_id)
        except Exception as exc:
            _LOG.warning(
                "Failed to get file message_id=%s file_id=%s: %s",
                pending.message_id,
                pending.file_id,
                exc,
            )
            return None, self._error_result_for(
                pending, f"get_file failed: {exc}"
            )
        file_path = getattr(file, "file_path", None)
        if not file_path or not str(file_path).strip():
            _LOG.warning(
                "Bot API returned empty file_path message_id=%s",
                pending.message_id,
            )
            return None, self._error_result_for(
                pending, "empty file_path"
            )
        if not Path(str(file_path)).is_absolute():
            _LOG.warning(
                "Bot API returned non-absolute file_path=%s message_id=%s",
                file_path,
                pending.message_id,
            )
            return None, self._error_result_for(
                pending,
                "file_path from local Bot API must be absolute",
            )
        return (
            MediaImportItem(
                file_path=str(file_path),
                file_unique_id=pending.file_unique_id or None,
                media_type=pending.media_type,
                chat_id=pending.chat_id,
                message_id=pending.message_id,
                caption=pending.caption,
                message_date=pending.message_date,
                media_group_id=pending.media_group_id,
                width=pending.width,
                height=pending.height,
                duration=pending.duration,
                author_name=pending.author_name,
                author_username=pending.author_username,
            ),
            None,
        )

    async def _process_batch(
        self, pending: Sequence[_PendingMedia]
    ) -> None:
        if not pending:
            return
        if not await self._is_guest_features_enabled():
            return
        results: list[Optional[MediaImportResult]] = [None] * len(pending)
        import_items: list[MediaImportItem] = []
        import_positions: list[int] = []

        for idx, item in enumerate(pending):
            media_item, error = await self._resolve_import_item(item)
            if error is not None:
                results[idx] = error
                continue
            if media_item is not None:
                import_items.append(media_item)
                import_positions.append(idx)

        if import_items:
            added_by = int(pending[0].user_id)
            group_id = pending[0].media_group_id
            try:
                imported = await asyncio.to_thread(
                    self._photos.import_media,
                    import_items,
                    added_by=added_by,
                    media_group_id=group_id,
                )
            except Exception as exc:
                _LOG.exception("Media import batch failed: %s", exc)
                imported = [
                    MediaImportResult(
                        created=False,
                        error=str(exc) or exc.__class__.__name__,
                        message_id=item.message_id,
                        file_unique_id=item.file_unique_id,
                        media_type=item.media_type,
                    )
                    for item in import_items
                ]
            if len(imported) != len(import_items):
                _LOG.error(
                    "Media import result count mismatch: got=%s expected=%s",
                    len(imported),
                    len(import_items),
                )
            for pos, result in zip(import_positions, imported):
                results[pos] = result
            for pos in import_positions[len(imported):]:
                results[pos] = self._error_result_for(
                    pending[pos], "media import returned no result"
                )
            if any(result.created for result in imported):
                try:
                    await self._ctx.services.td_bus.notify()
                except Exception:
                    _LOG.exception("Failed to notify TD event bus")

        chat = pending[0].message.chat
        success_emoji = _choose_emoji(
            chat, _SUCCESS_EMOJI, _SUCCESS_FALLBACKS
        )
        error_emoji = _choose_emoji(
            chat,
            _ERROR_EMOJI,
            _ERROR_FALLBACKS,
            exclude=success_emoji,
        )
        for item, result in zip(pending, results):
            if result is None:
                emoji = error_emoji
            elif result.error is not None:
                emoji = error_emoji
            elif result.created:
                emoji = success_emoji
            else:
                continue
            await _react(item.bot, item.message, emoji)
