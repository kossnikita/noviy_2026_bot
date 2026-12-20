from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.types import (
    BufferedInputFile,
    CopyTextButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from bot.ui import btn, esc, kb
from bot.utils.qr import make_qr_png_bytes
from bot.utils.telegram_errors import is_permanent_telegram_error
from core.constants import OutboxJobKind
from core.context import Services

log = logging.getLogger("bot.vouchers.delivery")


async def process_voucher_deliveries(
    bot: Bot,
    services: Services,
    *,
    lease_s: int = 60,
    max_jobs_per_pass: int = 500,
) -> int:
    processed = 0
    while processed < max_jobs_per_pass:
        job = await asyncio.to_thread(
            services.outbox.claim_job,
            kinds=(OutboxJobKind.VOUCHER_DM,),
            lease_s=lease_s,
        )
        if job is None:
            break
        processed += 1
        voucher_id = job.payload.get("voucher_id")
        user_id = job.payload.get("user_id")
        code = str(job.payload.get("code") or "").strip()
        if voucher_id is None or user_id is None or not code:
            await asyncio.to_thread(
                services.outbox.fail_job,
                job.id,
                "Invalid voucher_dm payload",
                max_attempts=1,
            )
            continue

        try:
            voucher = await asyncio.to_thread(
                services.vouchers.get_voucher, int(voucher_id)
            )
        except Exception as e:
            await asyncio.to_thread(
                services.outbox.fail_job, job.id, str(e), retry_delay_s=10
            )
            continue
        if voucher is None:
            await asyncio.to_thread(services.outbox.cancel_job, job.id)
            log.info(
                "Voucher id=%s no longer exists; cancelled delivery job id=%s",
                voucher_id,
                job.id,
            )
            continue

        log.info("Sending new voucher %s to user %s", code, user_id)
        try:
            png = await asyncio.to_thread(make_qr_png_bytes, code)
            photo = BufferedInputFile(
                png, filename=f"voucher_{code}.png"
            )
            sent = await bot.send_photo(
                chat_id=int(user_id),
                photo=photo,
                caption=f"Ваш ваучер: <b>{esc(code)}</b>",
                reply_markup=kb(
                    [
                        btn(
                            "Скопировать код",
                            copy_text=code,
                            style="primary",
                        )
                    ]
                ),
            )
        except Exception as e:
            permanent = is_permanent_telegram_error(e)
            await asyncio.to_thread(
                services.outbox.fail_job,
                job.id,
                str(e),
                retry_delay_s=15,
                max_attempts=1 if permanent else 8,
            )
            log.warning(
                "Failed to send voucher DM: user_id=%s code=%s err=%s",
                user_id,
                code,
                e,
            )
            continue

        message_id = int(sent.message_id)

        def _on_complete(s) -> None:
            services.voucher_messages.insert_message_in_tx(
                s,
                user_id=int(user_id),
                voucher_code=code,
                message_id=message_id,
            )

        await asyncio.to_thread(
            services.outbox.complete_job,
            job.id,
            on_complete=_on_complete,
        )
        log.info(
            "Sent voucher %s to user %s (message_id=%s)",
            code,
            user_id,
            message_id,
        )
    return processed


