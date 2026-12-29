from __future__ import annotations

import asyncio
from typing import Optional

from aiogram import Bot, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.context import BotContext, resolve_context
from bot.plugins.system.guest_payments.handlers import (
    GuestPaymentsController,
)


class Plugin:
    name = "guest_payments"
    oneshot_start_task = True

    def __init__(self, ctx: Optional[BotContext] = None) -> None:
        self._ctx = resolve_context(ctx)
        self._controller = GuestPaymentsController(self._ctx)
        self._startup_task: Optional[asyncio.Task[None]] = None

    def user_menu_button(self):
        return None

    def admin_menu_button(self):
        return ("💰 Сборы", "guest_payments:menu")

    def register_user(self, router: Router) -> None:
        return

    def register_admin(self, router: Router) -> None:
        self._controller.register_admin(router)

    def start(self, bot: Bot):
        if self._startup_task is None or self._startup_task.done():
            self._startup_task = asyncio.create_task(
                self._controller.startup_cleanup(bot),
                name="guest-payments-startup-cleanup",
            )
        return self._startup_task

    async def handle_command_while_waiting(
        self,
        bot: Bot,
        message: Message,
        state: FSMContext,
        raw_state: Optional[str],
    ) -> None:
        await self._controller.handle_command_while_waiting(
            bot, message, state, raw_state
        )
