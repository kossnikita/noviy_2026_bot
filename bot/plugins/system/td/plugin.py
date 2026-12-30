from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.enums import ChatType
from aiogram.types import Message

from bot.context import BotContext, resolve_context
from core.services import display_name

_LOG = logging.getLogger("td.commands")

USER_COMMAND_COOLDOWN_S = 30.0
CHAT_COMMAND_COOLDOWN_S = 5.0
USER_LINE_COOLDOWN_S = 5.0

LINE_MIN_LENGTH = 2
LINE_MAX_LENGTH = 80

# The ticker is public: links, contacts and codes must never reach the screen.
_LINE_FORBIDDEN_RE = re.compile(
    r"@|://|\bwww\.|\b[\w-]+\.(?:[a-z]{2,}|рф)\b(?:/|\b)"
    r"|\d(?:[\s().+-]*\d){4,}",
    re.IGNORECASE,
)

_GUEST_ALIASES = {
    "boom": "boom",
    "бум": "boom",
    "snow": "snow",
    "снег": "snow",
    "salute": "salute",
    "салют": "salute",
    "face": "face",
    "лицо": "face",
    "heads": "heads",
    "головы": "heads",
}

_ADMIN_COMMANDS = {
    "del",
    "ban",
    "unban",
    "black",
    "pause",
    "go",
    "next",
    "phase",
    "chat",
    "status",
}


def _parse_command(text: Optional[str]) -> Optional[tuple[str, str]]:
    if not text:
        return None
    stripped = text.strip()
    if not stripped.startswith("/"):
        return None
    body = stripped[1:]
    if not body:
        return None
    parts = body.split(maxsplit=1)
    token = parts[0]
    if "@" in token:
        token = token.split("@", 1)[0]
    token = token.strip().lower()
    if not token:
        return None
    rest = parts[1].strip() if len(parts) > 1 else ""
    return token, rest


def _is_guest_command(message: Message) -> bool:
    parsed = _parse_command(message.text)
    return bool(parsed and parsed[0] in _GUEST_ALIASES)


def _is_admin_command(message: Message) -> bool:
    parsed = _parse_command(message.text)
    return bool(parsed and parsed[0] in _ADMIN_COMMANDS)


def _line_text(message: Message) -> Optional[str]:
    """Text for the on-screen ticker, or None when it must not be shown."""
    text = " ".join((message.text or "").split())
    if not LINE_MIN_LENGTH <= len(text) <= LINE_MAX_LENGTH:
        return None
    if text.startswith("/") or _LINE_FORBIDDEN_RE.search(text):
        return None
    if message.forward_origin is not None or message.via_bot is not None:
        return None
    if message.from_user is None or message.from_user.is_bot:
        return None
    if any(
        entity.type in {"url", "text_link", "mention", "text_mention"}
        for entity in message.entities or []
    ):
        return None
    return text


def _message_author(message: Message) -> Optional[dict]:
    user = message.from_user
    if user is None:
        return None
    return {
        "tg_id": int(user.id),
        "name": display_name(
            getattr(user, "first_name", None),
            getattr(user, "last_name", None),
            getattr(user, "username", None),
            int(user.id),
        ),
        "username": getattr(user, "username", None) or None,
    }


def _message_by(message: Message) -> Optional[dict]:
    author = _message_author(message)
    if author is None:
        return None
    return {"tg_id": author["tg_id"], "name": author["name"]}


class Plugin:
    name = "td"

    def __init__(self, ctx: Optional[BotContext] = None) -> None:
        self._ctx = resolve_context(ctx)
        self._td = self._ctx.services.td
        self._users = self._ctx.services.users
        self._user_last: dict[int, float] = {}
        self._chat_last: dict[int, float] = {}
        self._line_last: dict[int, float] = {}

    def user_menu_button(self):
        return None

    def admin_menu_button(self):
        return None

    def register_user(self, router: Router) -> None:
        return

    def register_admin(self, router: Router) -> None:
        router.message.register(
            self._on_admin_command,
            F.chat.type == ChatType.PRIVATE,
            _is_admin_command,
        )

    def register_group(self, router: Router) -> None:
        router.message.register(
            self._on_guest_command,
            F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
            _is_guest_command,
        )
        router.message.register(
            self._on_admin_command,
            F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
            _is_admin_command,
        )
        router.message.register(
            self._on_chat_line,
            F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
            F.text,
        )

    async def _notify_td(self) -> None:
        try:
            await self._ctx.services.td_bus.notify()
        except Exception:
            _LOG.exception("Failed to notify TD event bus")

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

    async def _is_admin(self, user_id: int) -> bool:
        try:
            return bool(
                await asyncio.to_thread(self._users.is_admin, int(user_id))
            )
        except Exception:
            _LOG.exception("Failed to check admin flag user_id=%s", user_id)
            return False

    def _allow_guest_command(
        self, user_id: int, chat_id: int
    ) -> bool:
        now = time.monotonic()
        last_user = self._user_last.get(user_id)
        if (
            last_user is not None
            and now - last_user < USER_COMMAND_COOLDOWN_S
        ):
            return False
        last_chat = self._chat_last.get(chat_id)
        if (
            last_chat is not None
            and now - last_chat < CHAT_COMMAND_COOLDOWN_S
        ):
            return False
        self._user_last[user_id] = now
        self._chat_last[chat_id] = now
        return True

    async def _on_guest_command(
        self, message: Message, bot: Bot
    ) -> None:
        if not await self._is_guest_features_enabled():
            return
        parsed = _parse_command(message.text)
        author = _message_author(message)
        if parsed is None or author is None or message.chat is None:
            return
        token, rest = parsed
        command_name = _GUEST_ALIASES.get(token)
        if not command_name:
            return

        args: dict
        if command_name in {"boom", "snow", "salute"}:
            args = {}
        elif command_name == "face":
            reply = message.reply_to_message
            if reply is None:
                return
            reply_chat_id = (
                int(reply.chat.id)
                if getattr(reply, "chat", None) is not None
                else int(message.chat.id)
            )
            photo = await asyncio.to_thread(
                self._td.get_media_by_chat_message,
                reply_chat_id,
                int(reply.message_id),
            )
            if photo is None or not photo.public_id:
                return
            args = {"media_id": photo.public_id}
        elif command_name == "heads":
            person = rest.strip()
            if not person:
                return
            args = {"person": person}
        else:
            return

        if not self._allow_guest_command(
            int(author["tg_id"]), int(message.chat.id)
        ):
            return
        try:
            await asyncio.to_thread(
                self._td.emit_command,
                command_name,
                args,
                author,
            )
        except Exception:
            _LOG.exception(
                "Failed to emit TD command name=%s", command_name
            )
            return
        await self._notify_td()

    async def _on_chat_line(self, message: Message, bot: Bot) -> None:
        try:
            await self._emit_chat_line(message)
        except Exception:
            _LOG.exception("Failed to emit TD chat line")
        # Never swallow plain text: other group handlers may need it.
        raise SkipHandler

    async def _emit_chat_line(self, message: Message) -> None:
        text = _line_text(message)
        author = _message_author(message)
        if text is None or author is None:
            return
        user_id = int(author["tg_id"])
        now = time.monotonic()
        last = self._line_last.get(user_id)
        if last is not None and now - last < USER_LINE_COOLDOWN_S:
            return
        if not await self._is_guest_features_enabled():
            return
        state = await asyncio.to_thread(self._td.get_state)
        if not state["chat_media"]:
            return
        if await asyncio.to_thread(
            self._td.is_author_banned, user_id, author["username"]
        ):
            return
        self._line_last[user_id] = now
        await asyncio.to_thread(
            self._td.emit_command,
            "line",
            {"text": text, "message_id": int(message.message_id)},
            author,
        )
        await self._notify_td()

    async def _on_admin_command(
        self, message: Message, bot: Bot
    ) -> None:
        parsed = _parse_command(message.text)
        by = _message_by(message)
        if parsed is None or by is None or message.from_user is None:
            return
        if not await self._is_admin(int(message.from_user.id)):
            return
        token, rest = parsed

        if token == "del":
            reply = message.reply_to_message
            if reply is None:
                return
            reply_chat_id = (
                int(reply.chat.id)
                if getattr(reply, "chat", None) is not None
                else int(message.chat.id)
            )
            try:
                events = await asyncio.to_thread(
                    self._td.remove_media_by_chat_message,
                    reply_chat_id,
                    int(reply.message_id),
                    by,
                )
            except Exception:
                _LOG.exception("TD /del failed")
                return
            if events:
                await self._notify_td()
            return

        if token in {"ban", "unban"}:
            target = rest.split()[0] if rest.split() else ""
            if not target:
                return
            try:
                if token == "ban":
                    result = await asyncio.to_thread(
                        self._td.ban_author, target, by
                    )
                    if result.events:
                        await self._notify_td()
                else:
                    await asyncio.to_thread(
                        self._td.unban_author, target
                    )
            except Exception:
                _LOG.exception("TD /%s failed", token)
            return

        if token == "status":
            try:
                snapshot = await asyncio.to_thread(self._td.get_status)
            except Exception:
                _LOG.exception("TD /status failed")
                return
            if snapshot.is_stale():
                text = "экран не на связи"
            else:
                data = snapshot.data or {}
                fps = data.get("fps", "—")
                scene = data.get("scene", "—")
                queue = data.get("queue", "—")
                text = (
                    f"Экран: сцена {scene} · FPS {fps} · очередь {queue}"
                )
            try:
                await message.answer(text)
            except Exception:
                _LOG.exception("Failed to answer /status")
            return

        event = None
        if token == "black":
            event = await asyncio.to_thread(self._td.toggle_blackout, by)
        elif token == "pause":
            event = await asyncio.to_thread(
                self._td.apply_control, "pause", True, by
            )
        elif token == "go":
            event = await asyncio.to_thread(
                self._td.apply_control, "pause", False, by
            )
        elif token == "next":
            event = await asyncio.to_thread(
                self._td.apply_control, "next", None, by
            )
        elif token == "phase":
            phase_value = rest.split()[0].lower() if rest.split() else ""
            event = await asyncio.to_thread(
                self._td.apply_control, "phase", phase_value, by
            )
        elif token == "chat":
            value_token = rest.split()[0].lower() if rest.split() else ""
            if value_token == "on":
                event = await asyncio.to_thread(
                    self._td.apply_control, "chat_media", True, by
                )
            elif value_token == "off":
                event = await asyncio.to_thread(
                    self._td.apply_control, "chat_media", False, by
                )
        if event is not None:
            await self._notify_td()
