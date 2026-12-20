from __future__ import annotations

import asyncio
import logging

from aiogram import Bot

from bot.utils.telegram_errors import is_message_not_found_error
from core.context import Services

log = logging.getLogger("bot.vouchers.cleanup")


async def process_voucher_message_cleanup(
    bot: Bot,
    services: Services,
    *,
    lease_s: int = 60,
    max_records_per_pass: int = 500,
) -> int:
    processed = 0
    cursor = 0
    while processed < max_records_per_pass:
        candidate = await asyncio.to_thread(
            services.voucher_messages.claim_next_cleanup,
            after_id=cursor,
            lease_s=lease_s,
        )
        if candidate is None:
            break
        cursor = candidate.id
        processed += 1
        try:
            await bot.delete_message(
                chat_id=candidate.user_id,
                message_id=candidate.message_id,
            )
        except Exception as e:
            if is_message_not_found_error(e):
                await asyncio.to_thread(
                    services.voucher_messages.mark_cleanup_deleted,
                    candidate.id,
                )
                log.info(
                    "Voucher message %s already missing in Telegram; marked deleted",
                    candidate.message_id,
                )
            else:
                await asyncio.to_thread(
                    services.voucher_messages.mark_cleanup_retry,
                    candidate.id,
                    str(e),
                )
                log.warning(
                    "Failed to delete Telegram message %s for user %s: %s",
                    candidate.message_id,
                    candidate.user_id,
                    e,
                )
            continue

        await asyncio.to_thread(
            services.voucher_messages.mark_cleanup_deleted, candidate.id
        )
        log.info(
            "Successfully deleted Telegram message %s for user %s",
            candidate.message_id,
            candidate.user_id,
        )
    return processed


