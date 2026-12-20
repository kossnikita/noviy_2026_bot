from __future__ import annotations

import logging
from typing import Optional

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot.context import BotContext, resolve_context

_LOG = logging.getLogger("player")
_PLAYER_ADMIN_CB = "player:admin"
_PLAYER_CMD_CB_PREFIX = "player:cmd:"


class Plugin:
    name = "Player"

    def __init__(self, ctx: Optional[BotContext] = None) -> None:
        self._ctx = resolve_context(ctx)
        self._admin_id = int(self._ctx.admin_id)
        self._player = self._ctx.player

    def user_menu_button(self):
        return None

    def keyboard(self) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="▶️ Воспроизвести",
                        callback_data=_PLAYER_CMD_CB_PREFIX + "play",
                    ),
                    InlineKeyboardButton(
                        text="⏸ Пауза",
                        callback_data=_PLAYER_CMD_CB_PREFIX + "pause",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="⏮ Предыдующий",
                        callback_data=_PLAYER_CMD_CB_PREFIX + "prev",
                    ),
                    InlineKeyboardButton(
                        text="⏭ Следующий",
                        callback_data=_PLAYER_CMD_CB_PREFIX + "next",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        text="🔀 Создать плейлист",
                        callback_data=_PLAYER_CMD_CB_PREFIX + "playlist",
                    ),
                ],
            ]
        )

    async def execute_command(self, cmd: str):
        return await self._player.execute_command(cmd)

    call_api_command = execute_command

    def admin_menu_button(self):
        return ("🟢 Плеер оверлея", _PLAYER_ADMIN_CB)

    def register_user(self, router: Router) -> None:
        return

    def register_admin(self, router: Router) -> None:
        @router.message(Command("player"), F.chat.type == ChatType.PRIVATE)
        async def cmd_player(message: Message) -> None:
            if not message.from_user or message.from_user.id != self._admin_id:
                return
            await message.answer(
                "Пульт управления оверлеем:", reply_markup=self.keyboard()
            )

        @router.callback_query(F.data == _PLAYER_ADMIN_CB)
        async def admin_panel(cb: CallbackQuery) -> None:
            if not cb.from_user or cb.from_user.id != self._admin_id:
                return
            await cb.answer()
            if cb.message:
                await cb.message.answer(
                    "Пульт управления оверлеем:", reply_markup=self.keyboard()
                )

        @router.callback_query(F.data.startswith(_PLAYER_CMD_CB_PREFIX))
        async def handle_cmd(cb: CallbackQuery) -> None:
            if not cb.from_user or cb.from_user.id != self._admin_id:
                return
            cmd = (cb.data or "").split(":", 2)[-1]
            try:
                await self.call_api_command(cmd)
            except Exception as e:
                _LOG.exception("Player command failed: %s", e)
                await cb.answer("Ошибка плеера", show_alert=True)
                return
            await cb.answer(f"Выполнено: {cmd}")
