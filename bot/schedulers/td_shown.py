from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.types import ReactionTypeEmoji

from bot.utils.telegram_errors import (
    is_message_not_found_error,
    is_permanent_telegram_error,
)
from core.constants import OutboxJobKind
from core.context import Services

log = logging.getLogger("bot.td.shown")


async def process_td_media_shown(
    bot: Bot,
    services: Services,
    *,
    lease_s: int = 60,
    max_jobs_per_pass: int = 200,
) -> int:
    processed = 0
    while processed < max_jobs_per_pass:
        job = await asyncio.to_thread(
            services.outbox.claim_job,
            kinds=(OutboxJobKind.TD_MEDIA_SHOWN,),
            lease_s=lease_s,
        )
        if job is None:
            break
        processed += 1
        chat_id = job.payload.get("chat_id")
        message_id = job.payload.get("message_id")
        if chat_id is None or message_id is None:
            await asyncio.to_thread(
                services.outbox.fail_job,
                job.id,
                "Invalid td_media_shown payload",
                max_attempts=1,
            )
            continue
        try:
            await bot.set_message_reaction(
                chat_id=int(chat_id),
                message_id=int(message_id),
                reaction=[ReactionTypeEmoji(emoji="🔥")],
            )
        except Exception as exc:
            if is_message_not_found_error(exc):
                await asyncio.to_thread(
                    services.outbox.complete_job, job.id
                )
                log.info(
                    "TD shown message already missing chat_id=%s message_id=%s",
                    chat_id,
                    message_id,
                )
            else:
                permanent = is_permanent_telegram_error(exc)
                await asyncio.to_thread(
                    services.outbox.fail_job,
                    job.id,
                    str(exc),
                    retry_delay_s=10,
                    max_attempts=1 if permanent else 5,
                )
                log.warning(
                    "Failed to set TD shown reaction chat_id=%s message_id=%s: %s",
                    chat_id,
                    message_id,
                    exc,
                )
            continue
        await asyncio.to_thread(services.outbox.complete_job, job.id)
        log.info(
            "Set TD shown reaction chat_id=%s message_id=%s",
            chat_id,
            message_id,
        )
    return processed


async def run_td_shown_sync(
    *,
    bot: Bot,
    services: Services,
    interval_s: float = 2.0,
) -> None:
    log.info("TD shown sync started (interval_s=%.2f)", interval_s)
    while True:
        try:
            await process_td_media_shown(bot, services)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("TD shown sync loop crashed")
        await asyncio.sleep(interval_s)
