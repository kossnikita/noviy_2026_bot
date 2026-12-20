from __future__ import annotations

import asyncio

from aiogram import Bot

from bot.context import BotContext
from bot.schedulers.vouchers_sync import run_voucher_sync
from bot.plugins.loader import registry


def start_bot_background_tasks(bot: Bot, ctx: BotContext) -> list[asyncio.Task]:
    tasks: list[asyncio.Task] = list(
        registry.start_system_background_tasks(bot)
    )
    tasks.append(
        asyncio.create_task(
            run_voucher_sync(bot=bot, services=ctx.services),
            name="voucher-sync",
        )
    )
    return tasks


async def stop_tasks(tasks: list[asyncio.Task]) -> None:
    for task in tasks:
        if not task.done():
            task.cancel()
    for task in tasks:
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
