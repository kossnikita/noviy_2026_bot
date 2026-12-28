from __future__ import annotations

import asyncio
import logging
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    Message,
)

from bot.context import BotContext, resolve_context
from bot.ui import Card, btn, esc, kb, safe_answer, send_card

_LOG = logging.getLogger("player")
_PLAYER_ADMIN_CB = "player:admin"
_PLAYER_CMD_CB_PREFIX = "player:cmd:"

_CMD_LABELS = {
    "play": "воспроизведение",
    "pause": "пауза",
    "prev": "предыдущий трек",
    "next": "следующий трек",
    "playlist": "создание плейлиста",
}


class Plugin:
    name = "Player"

    def __init__(self, ctx: Optional[BotContext] = None) -> None:
        self._ctx = resolve_context(ctx)
        self._player = self._ctx.player

    async def _is_admin(self, user_id: int) -> bool:
        try:
            return await asyncio.to_thread(
                self._ctx.services.users.is_admin, int(user_id)
            )
        except Exception:
            _LOG.exception("Failed to check admin flag user_id=%s", user_id)
            return False

    def user_menu_button(self):
        return None

    def keyboard(
        self,
        state: Optional[dict] = None,
        *,
        busy: bool = False,
    ) -> InlineKeyboardMarkup:
        return kb(
            [
                btn(
                    "▶️ Воспроизвести",
                    callback_data=_PLAYER_CMD_CB_PREFIX + "play",
                    style="success",
                    disabled=busy,
                ),
                btn(
                    "⏸ Пауза",
                    callback_data=_PLAYER_CMD_CB_PREFIX + "pause",
                    style="primary",
                    disabled=busy,
                ),
            ],
            [
                btn(
                    "⏮ Предыдущий",
                    callback_data=_PLAYER_CMD_CB_PREFIX + "prev",
                    disabled=busy,
                ),
                btn(
                    "⏭ Следующий",
                    callback_data=_PLAYER_CMD_CB_PREFIX + "next",
                    disabled=busy,
                ),
            ],
            [
                btn(
                    "🔀 Создать плейлист",
                    callback_data=_PLAYER_CMD_CB_PREFIX + "playlist",
                    disabled=busy,
                )
            ],
            [
                btn(
                    "⬅️ В админ-панель",
                    callback_data="admin:menu",
                    disabled=busy,
                )
            ],
        )

    def render_text(
        self, state: Optional[dict], *, busy: bool = False
    ) -> str:
        lines = ["🎛 <b>Пульт управления оверлеем</b>", ""]
        if busy:
            lines.append("Выполняю команду…")
            lines.append("")
        if state is None:
            lines.append("Состояние плеера недоступно.")
            return "\n".join(lines)
        current = state.get("current")
        if isinstance(current, dict) and current:
            lines.append(
                f"Сейчас: <b>{esc(current.get('artist') or '—')}</b> — "
                f"<b>{esc(current.get('name') or '—')}</b>"
            )
        else:
            lines.append("Сейчас: ничего не играет")
        playing = bool(state.get("playing"))
        lines.append(
            "Статус: " + ("▶️ Играет" if playing else "⏸ Пауза")
        )
        playlist = state.get("playlist") or []
        lines.append(f"Треков в плейлисте: {len(playlist)}")
        return "\n".join(lines)

    async def _load_state(self) -> Optional[dict]:
        try:
            return await self._player.get_state_payload()
        except Exception as e:
            _LOG.warning("Failed to load player state: %s", e)
            return None

    async def execute_command(self, cmd: str):
        return await self._player.execute_command(cmd)

    call_api_command = execute_command

    def admin_menu_button(self):
        return ("🟢 Плеер оверлея", _PLAYER_ADMIN_CB)

    async def _edit_panel(
        self,
        bot: Bot,
        chat_id: int,
        card: Optional[Card],
        state: Optional[dict],
        *,
        busy: bool = False,
        prefix_text: Optional[str] = None,
    ) -> None:
        text = self.render_text(state, busy=busy)
        if prefix_text:
            text = f"{prefix_text}\n\n{text}"
        markup = self.keyboard(state, busy=busy)
        if card is not None:
            if await card.edit(text, reply_markup=markup):
                return
        await send_card(bot, chat_id, text, reply_markup=markup)

    def register_user(self, router: Router) -> None:
        return

    def register_admin(self, router: Router) -> None:
        @router.message(Command("player"), F.chat.type == ChatType.PRIVATE)
        async def cmd_player(message: Message, bot: Bot) -> None:
            if not message.from_user or not await self._is_admin(
                int(message.from_user.id)
            ):
                return
            state = await self._load_state()
            await send_card(
                bot,
                int(message.chat.id),
                self.render_text(state),
                reply_markup=self.keyboard(state),
            )

        @router.callback_query(F.data == _PLAYER_ADMIN_CB)
        async def admin_panel(cb: CallbackQuery, bot: Bot) -> None:
            if not cb.from_user or not await self._is_admin(
                int(cb.from_user.id)
            ):
                await safe_answer(
                    cb, "Недостаточно прав", show_alert=True
                )
                return
            state = await self._load_state()
            if cb.message:
                card = Card.from_message(bot, cb.message)
                await self._edit_panel(
                    bot, int(cb.message.chat.id), card, state
                )
            await safe_answer(cb)

        @router.callback_query(F.data.startswith(_PLAYER_CMD_CB_PREFIX))
        async def handle_cmd(cb: CallbackQuery, bot: Bot) -> None:
            if not cb.from_user or not await self._is_admin(
                int(cb.from_user.id)
            ):
                await safe_answer(
                    cb, "Недостаточно прав", show_alert=True
                )
                return
            cmd = (cb.data or "")[len(_PLAYER_CMD_CB_PREFIX) :]
            label = _CMD_LABELS.get(cmd, cmd)
            card = (
                Card.from_message(bot, cb.message) if cb.message else None
            )
            chat_id = (
                int(cb.message.chat.id)
                if cb.message
                else int(cb.from_user.id)
            )
            await safe_answer(cb, f"Выполняю: {label}")

            state = await self._load_state()
            if card is not None:
                await self._edit_panel(
                    bot,
                    chat_id,
                    card,
                    state,
                    busy=True,
                )

            error_text = None
            try:
                await self.call_api_command(cmd)
            except Exception as e:
                _LOG.exception("Player command failed: %s", e)
                error_text = "⚠️ Не удалось выполнить команду плеера."

            state = await self._load_state()
            if card is not None:
                await self._edit_panel(
                    bot,
                    chat_id,
                    card,
                    state,
                    prefix_text=error_text,
                )
