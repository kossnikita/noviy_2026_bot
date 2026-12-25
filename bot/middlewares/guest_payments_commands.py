from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable, Dict, Optional

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import Message, TelegramObject

from bot.plugins.system.guest_payments.states import (
    GuestPaymentsStates,
)

_LOG = logging.getLogger("guest_payments.middleware")


class ClearGuestPaymentsWaitOnCommandMiddleware(BaseMiddleware):
    """Interrupts guest payments waiting flows when a command arrives.

    Mirrors ClearTracksWaitOnCommandMiddleware but runs before routers (and
    before RegistrationRequiredMiddleware) so commands like /start, /help,
    /menu and /admin both clean pending UI and still reach their handlers.
    """

    def __init__(self, resolver: Optional[Callable[[], Any]] = None):
        super().__init__()
        self._resolver = resolver

    def _find_plugin(self) -> Any:
        if self._resolver is not None:
            try:
                return self._resolver()
            except Exception:
                _LOG.exception("Guest payments plugin resolver failed")
                return None
        from bot.plugins.loader import registry

        for plugin in registry.system_plugins:
            if getattr(plugin, "name", None) == "guest_payments":
                return plugin
        for plugin in registry.system_plugins:
            if callable(
                getattr(plugin, "handle_command_while_waiting", None)
            ):
                return plugin
        return None

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        try:
            if isinstance(event, Message):
                text = getattr(event, "text", None)
                raw_state = data.get("raw_state")
                state = data.get("state")
                if (
                    text
                    and text.startswith("/")
                    and getattr(event.chat, "type", None)
                    == ChatType.PRIVATE
                    and raw_state
                    in GuestPaymentsStates.__all_states_names__
                    and state is not None
                ):
                    plugin = self._find_plugin()
                    if plugin is not None:
                        bot = data.get("bot")
                        await plugin.handle_command_while_waiting(
                            bot, event, state, raw_state
                        )
                        try:
                            if await state.get_state() is None:
                                data["raw_state"] = None
                        except Exception:
                            pass
        except Exception:
            _LOG.exception(
                "Failed to interrupt guest payments state on command"
            )
        return await handler(event, data)
