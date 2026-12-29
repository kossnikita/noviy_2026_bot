from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any, Iterable, Optional

from aiogram import Bot

from bot.config import Config
from bot.routers.admin.time_utils import get_timezone
from bot.ui import DISABLED_PREVIEW, esc
from bot.utils.telegram_errors import is_permanent_telegram_error
from core.constants import OutboxJobKind, SettingKey
from core.context import Services

REMINDER_MAX_USERS = 25
REMINDER_MAX_CHARS = 3700
REMINDER_POLL_SECONDS = 15.0
REMINDER_MAX_JOBS_PER_PASS = 100

_REMINDER_TITLE = "💸 <b>Напоминание об оплате взноса</b>"
_REMINDER_PART_MARKER_RESERVE = "\n(часть 9999/9999)"

_LOG = logging.getLogger("guest_payment_reminders")

_EMPTY_TIME_REASON = "GUEST_FEE_REMINDER_TIME is empty"


def parse_reminder_time(raw: str) -> Optional[str]:
    text = (raw or "").strip()
    if not text:
        return None
    parts = text.split(":")
    if len(parts) != 2:
        return None
    hour_raw, minute_raw = parts
    if not hour_raw.isascii() or not hour_raw.isdigit():
        return None
    if not minute_raw.isascii() or not minute_raw.isdigit():
        return None
    if not (1 <= len(hour_raw) <= 2) or len(minute_raw) != 2:
        return None
    hour = int(hour_raw)
    minute = int(minute_raw)
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def _user_link(user: Any) -> str:
    first = str(getattr(user, "first_name", "") or "").strip()
    last = str(getattr(user, "last_name", "") or "").strip()
    name = " ".join(part for part in (first, last) if part).strip()
    username = str(getattr(user, "username", "") or "").strip()
    user_id = int(getattr(user, "id"))
    if name:
        label = name
    elif username:
        label = username if username.startswith("@") else f"@{username}"
    else:
        label = f"id {user_id}"
    return f'• <a href="tg://user?id={user_id}">{esc(label)}</a>'


def _header(total: int, collection_title: str) -> list[str]:
    return [
        _REMINDER_TITLE,
        f"Сбор: <b>{esc(collection_title)}</b>",
        f"Должников: <b>{total}</b>",
    ]


def _render_part(
    total: int,
    lines: list[str],
    *,
    collection_title: str,
    part: int,
    parts: int,
) -> str:
    header = _header(total, collection_title)
    if parts > 1:
        header.append(f"(часть {part}/{parts})")
    return "\n".join(header) + "\n\n" + "\n".join(lines)


def build_reminder_messages(
    users: Iterable[Any], *, collection_title: str
) -> list[str]:
    lines = [_user_link(user) for user in users]
    if not lines:
        return []
    total = len(lines)
    header_reserve = (
        len("\n".join(_header(total, collection_title)))
        + 2
        + len(_REMINDER_PART_MARKER_RESERVE)
    )
    budget = max(1, REMINDER_MAX_CHARS - header_reserve)
    chunks: list[list[str]] = []
    current: list[str] = []
    current_len = 0
    for line in lines:
        addition = len(line) + (1 if current else 0)
        if current and (
            len(current) >= REMINDER_MAX_USERS
            or current_len + addition > budget
        ):
            chunks.append(current)
            current = []
            current_len = 0
            addition = len(line)
        current.append(line)
        current_len += addition
    if current:
        chunks.append(current)
    parts = len(chunks)
    return [
        _render_part(
            total,
            chunk,
            collection_title=collection_title,
            part=index + 1,
            parts=parts,
        )
        for index, chunk in enumerate(chunks)
    ]


def maybe_schedule_due_reminders(
    *,
    services: Services,
    now_utc: datetime,
    tz_name: str,
    target_time: str,
) -> int:
    now = (
        now_utc
        if now_utc.tzinfo is not None
        else now_utc.replace(tzinfo=UTC)
    )
    local = now.astimezone(get_timezone(tz_name))
    if local.strftime("%H:%M") != target_time:
        return 0
    collections = services.collections.list_reminder_collections()
    if not collections:
        return 0
    local_date = local.strftime("%Y-%m-%d")
    last_date = services.settings.get(
        SettingKey.GUEST_PAYMENT_REMINDER_LAST_DATE
    )
    if last_date == local_date:
        return 0
    chat_ids = services.chats.group_chat_ids()
    created = 0
    for collection in collections:
        users = services.guest_payments.list_all_unpaid_users(
            int(collection.id)
        )
        if not users:
            continue
        messages = build_reminder_messages(
            users, collection_title=collection.title
        )
        total_parts = len(messages)
        for chat_id in chat_ids:
            for part, text in enumerate(messages, start=1):
                dedup_key = (
                    f"guest_payment_reminder:{local_date}:"
                    f"{int(collection.id)}:{chat_id}:{part}"
                )
                enqueued = services.outbox.enqueue(
                    kind=OutboxJobKind.GUEST_PAYMENT_REMINDER,
                    dedup_key=dedup_key,
                    payload={
                        "chat_id": chat_id,
                        "text": text,
                        "date": local_date,
                        "part": part,
                        "parts": total_parts,
                        "collection_id": int(collection.id),
                    },
                )
                if enqueued:
                    created += 1
    services.settings.set(
        SettingKey.GUEST_PAYMENT_REMINDER_LAST_DATE, local_date
    )
    return created


def _parse_reminder_payload(
    payload: dict[str, Any],
) -> Optional[tuple[int, str, str, Optional[int]]]:
    chat_id_raw = payload.get("chat_id")
    if chat_id_raw is None:
        return None
    try:
        chat_id = int(chat_id_raw)
    except (TypeError, ValueError):
        return None
    text = payload.get("text")
    date = payload.get("date")
    if not isinstance(text, str) or not text.strip():
        return None
    if not isinstance(date, str) or not date.strip():
        return None
    collection_id_raw = payload.get("collection_id")
    collection_id: Optional[int] = None
    if collection_id_raw is not None:
        try:
            collection_id = int(collection_id_raw)
        except (TypeError, ValueError):
            return None
    return chat_id, text, date, collection_id


async def process_guest_payment_reminder_jobs(
    *,
    bot: Bot,
    services: Services,
    now_utc: datetime,
    tz_name: str,
) -> int:
    now = (
        now_utc
        if now_utc.tzinfo is not None
        else now_utc.replace(tzinfo=UTC)
    )
    today_local = now.astimezone(get_timezone(tz_name)).strftime("%Y-%m-%d")
    processed = 0
    while processed < REMINDER_MAX_JOBS_PER_PASS:
        job = await asyncio.to_thread(
            services.outbox.claim_job,
            kinds=(OutboxJobKind.GUEST_PAYMENT_REMINDER,),
            lease_s=60,
        )
        if job is None:
            break
        processed += 1
        parsed = _parse_reminder_payload(job.payload or {})
        if parsed is None:
            await asyncio.to_thread(
                services.outbox.fail_job,
                job.id,
                "Invalid guest_payment_reminder payload",
                max_attempts=1,
            )
            _LOG.warning(
                "Invalid guest_payment_reminder payload job_id=%s", job.id
            )
            continue
        chat_id, text, date, collection_id = parsed
        if date != today_local:
            await asyncio.to_thread(services.outbox.cancel_job, job.id)
            _LOG.info(
                "Cancelled stale guest payment reminder job_id=%s date=%s today=%s",
                job.id,
                date,
                today_local,
            )
            continue
        try:
            await bot.send_message(
                chat_id,
                text,
                parse_mode="HTML",
                link_preview_options=DISABLED_PREVIEW,
            )
        except Exception as exc:
            permanent = is_permanent_telegram_error(exc)
            await asyncio.to_thread(
                services.outbox.fail_job,
                job.id,
                str(exc),
                retry_delay_s=30,
                max_attempts=1 if permanent else 5,
            )
            _LOG.warning(
                "Failed to send guest payment reminder chat_id=%s: %s",
                chat_id,
                exc,
            )
            continue
        await asyncio.to_thread(services.outbox.complete_job, job.id)
        _LOG.info(
            "Sent guest payment reminder collection_id=%s chat_id=%s "
            "date=%s part=%s/%s",
            collection_id,
            chat_id,
            date,
            (job.payload or {}).get("part"),
            (job.payload or {}).get("parts"),
        )
    return processed


def resolve_reminder_target_time(
    config: Optional[Config],
) -> tuple[Optional[str], str]:
    if config is None:
        return None, _EMPTY_TIME_REASON
    raw = (config.guest_fee_reminder_time or "").strip()
    if not raw:
        return None, _EMPTY_TIME_REASON
    target_time = parse_reminder_time(raw)
    if target_time is None:
        return None, f"invalid GUEST_FEE_REMINDER_TIME={raw!r}"
    return target_time, ""


def log_reminders_disabled(reason: str) -> None:
    if reason == _EMPTY_TIME_REASON:
        _LOG.info("Guest payment reminders disabled: %s", reason)
    else:
        _LOG.warning("Guest payment reminders disabled: %s", reason)


async def run_guest_payment_reminders(
    *,
    bot: Bot,
    services: Services,
    config: Optional[Config],
    poll_seconds: float = REMINDER_POLL_SECONDS,
) -> None:
    target_time, problem = resolve_reminder_target_time(config)
    if target_time is None or config is None:
        log_reminders_disabled(problem)
        return
    _LOG.info(
        "Guest payment reminders started (time=%s timezone=%s)",
        target_time,
        config.event_timezone,
    )
    tz_name = config.event_timezone
    while True:
        try:
            now_utc = datetime.now(UTC)
            created = await asyncio.to_thread(
                maybe_schedule_due_reminders,
                services=services,
                now_utc=now_utc,
                tz_name=tz_name,
                target_time=target_time,
            )
            if created:
                _LOG.info(
                    "Scheduled guest payment reminder jobs count=%s",
                    created,
                )
            await process_guest_payment_reminder_jobs(
                bot=bot,
                services=services,
                now_utc=now_utc,
                tz_name=tz_name,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOG.exception("Guest payment reminders loop crashed")
        await asyncio.sleep(poll_seconds)
