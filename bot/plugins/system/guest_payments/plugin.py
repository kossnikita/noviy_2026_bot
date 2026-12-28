from __future__ import annotations

import asyncio
import logging
from typing import Optional

from aiogram import Bot, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.context import BotContext, resolve_context
from core.services.guest_payments import (
    FeeConfig,
    FeeConfigError,
    parse_fee_config,
)
from bot.plugins.system.guest_payments.handlers import (
    GuestPaymentsController,
)

_LOG = logging.getLogger("guest_payments")


class Plugin:
    name = "guest_payments"
    oneshot_start_task = True

    def __init__(self, ctx: Optional[BotContext] = None) -> None:
        self._ctx = resolve_context(ctx)
        cfg = self._ctx.config
        amount_raw = cfg.guest_fee_amount if cfg is not None else ""
        currency_raw = (
            cfg.guest_fee_currency if cfg is not None else "KZT"
        )
        tolerance_raw = (
            cfg.guest_fee_tolerance_percent if cfg is not None else "10"
        )
        fee: Optional[FeeConfig]
        try:
            fee = parse_fee_config(
                amount_raw, currency_raw, tolerance_raw
            )
        except FeeConfigError as exc:
            fee = None
            if self._ctx.services.settings.get_guest_fee_config() is None:
                _LOG.warning("Guest payments section disabled: %s", exc)
        self._controller = GuestPaymentsController(self._ctx, fee)
        self._startup_task: Optional[asyncio.Task[None]] = None

    def user_menu_button(self):
        return None

    def admin_menu_button(self):
        if self._controller.current_fee() is None:
            return None
        return ("💰 Оплаты", "guest_payments:menu")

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
