from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from aiogram import Bot

from bot.utils.telegram_errors import is_permanent_telegram_error
from core.context import Services
from core.constants import OutboxJobKind

_LOG = logging.getLogger("tracks_closure")


def _get_close_ts(settings) -> int | None:
    return settings.get_tracks_close_ts()


def _announce_text(close_ts: int) -> str:
    close_dt = datetime.fromtimestamp(close_ts, tz=timezone.utc)
    return (
        "⚠️ Внимание! Список треков закроется через 15 минут.\n"
        "После закрытия нельзя добавлять или удалять треки.\n\n"
        f"Время закрытия (UTC): {close_dt:%Y-%m-%d %H:%M}"
    )


async def process_tracks_close_jobs(bot: Bot, services: Services) -> int:
    """Claim and deliver pending tracks-close announcement jobs."""
    processed = 0
    max_jobs = 100
    while processed < max_jobs:
        job = await asyncio.to_thread(
            services.outbox.claim_job,
            kinds=(OutboxJobKind.TRACKS_CLOSE_ANNOUNCE,),
            lease_s=60,
        )
        if job is None:
            break
        processed += 1
        close_ts = job.payload.get("close_ts")
        chat_id = job.payload.get("chat_id")
        try:
            current_close_ts, _announced = await asyncio.to_thread(
                services.settings.get_tracks_close_state
            )
        except Exception as e:
            _LOG.warning("Failed to read tracks close state: %s", e)
            await asyncio.to_thread(
                services.outbox.fail_job, job.id, str(e), retry_delay_s=15
            )
            continue
        if (
            current_close_ts is None
            or close_ts is None
            or int(current_close_ts) != int(close_ts)
        ):
            await asyncio.to_thread(services.outbox.cancel_job, job.id)
            _LOG.info(
                "Cancelled stale tracks_close job id=%s payload_close_ts=%s current=%s",
                job.id,
                close_ts,
                current_close_ts,
            )
            continue
        if chat_id is None:
            await asyncio.to_thread(services.outbox.cancel_job, job.id)
            continue
        try:
            await bot.send_message(int(chat_id), _announce_text(int(close_ts)))
        except Exception as e:
            permanent = is_permanent_telegram_error(e)
            await asyncio.to_thread(
                services.outbox.fail_job,
                job.id,
                str(e),
                retry_delay_s=30,
                max_attempts=1 if permanent else 8,
            )
            _LOG.warning(
                "Failed to send tracks close announcement chat_id=%s: %s",
                chat_id,
                e,
            )
            continue
        await asyncio.to_thread(services.outbox.complete_job, job.id)
        _LOG.info(
            "Sent tracks close announcement chat_id=%s close_ts=%s",
            chat_id,
            close_ts,
        )
    return processed


async def run_tracks_closure_scheduler(
    bot: Bot,
    services: Services,
    *,
    poll_seconds: float = 30.0,
) -> None:
    """Schedule and deliver 15-minute tracks close announcements via outbox."""
    while True:
        try:
            created = await asyncio.to_thread(
                services.settings.maybe_schedule_tracks_close_announcement
            )
            if created:
                _LOG.info(
                    "Scheduled tracks close announcement jobs count=%s",
                    created,
                )
            await process_tracks_close_jobs(bot, services)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            _LOG.warning("Tracks closure scheduler error: %s", e)

        await asyncio.sleep(poll_seconds)
