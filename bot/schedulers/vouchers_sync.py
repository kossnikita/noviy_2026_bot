from __future__ import annotations

import asyncio
import logging

from aiogram import Bot

from bot.schedulers.voucher_cleanup import process_voucher_message_cleanup
from bot.schedulers.voucher_delivery import process_voucher_deliveries
from core.context import Services

log = logging.getLogger("bot.vouchers.sync")


async def run_voucher_sync(
    *,
    bot: Bot,
    services: Services,
    interval_s: float = 10.0,
) -> None:
    log.info("Voucher sync started (interval_s=%.2f)", interval_s)

    while True:
        try:
            await process_voucher_deliveries(bot, services)
            await process_voucher_message_cleanup(bot, services)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Voucher sync loop crashed")

        await asyncio.sleep(interval_s)


async def run_voucher_sync_once(
    *,
    bot: Bot,
    services: Services,
) -> None:
    """Single pass helper (used by tests)."""
    await process_voucher_deliveries(bot, services)
    await process_voucher_message_cleanup(bot, services)
