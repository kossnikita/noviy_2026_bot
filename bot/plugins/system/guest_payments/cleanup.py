from __future__ import annotations

import asyncio
import inspect
import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Awaitable, Callable, Optional

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)

_LOG = logging.getLogger("guest_payments.cleanup")

_MISSING_MARKERS = (
    "message to delete not found",
    "message not found",
    "message can't be found",
    "message_id_invalid",
)


class DeleteOutcome(StrEnum):
    DELETED = "deleted"
    MISSING = "missing"
    PERMANENT = "permanent"
    TEMPORARY = "temporary"


@dataclass(frozen=True)
class DeleteResult:
    outcome: DeleteOutcome
    error: Optional[str] = None


def classify_delete_error(exc: BaseException) -> DeleteResult:
    if isinstance(exc, TelegramBadRequest):
        message = str(exc).lower()
        if any(marker in message for marker in _MISSING_MARKERS):
            return DeleteResult(DeleteOutcome.MISSING, str(exc))
        return DeleteResult(DeleteOutcome.PERMANENT, str(exc))
    if isinstance(exc, TelegramForbiddenError):
        return DeleteResult(DeleteOutcome.PERMANENT, str(exc))
    if isinstance(exc, TelegramRetryAfter):
        return DeleteResult(DeleteOutcome.TEMPORARY, str(exc))
    if isinstance(exc, TelegramAPIError):
        return DeleteResult(DeleteOutcome.TEMPORARY, str(exc))
    return DeleteResult(DeleteOutcome.TEMPORARY, repr(exc))


async def safe_delete(
    bot: Bot,
    chat_id: int,
    message_id: int,
    *,
    clear_markup: bool = False,
) -> DeleteResult:
    cid = int(chat_id)
    mid = int(message_id)
    if clear_markup:
        try:
            await bot.edit_message_reply_markup(
                chat_id=cid,
                message_id=mid,
                reply_markup=None,
            )
        except Exception:
            pass
    try:
        await bot.delete_message(chat_id=cid, message_id=mid)
        return DeleteResult(DeleteOutcome.DELETED)
    except Exception as exc:
        return classify_delete_error(exc)


async def delete_tracked_message(
    bot: Bot,
    service: Any,
    chat_id: int,
    message_id: int,
    *,
    clear_markup: bool = False,
) -> DeleteResult:
    cid = int(chat_id)
    mid = int(message_id)
    result = await safe_delete(
        bot, cid, mid, clear_markup=clear_markup
    )
    if result.outcome in {
        DeleteOutcome.DELETED,
        DeleteOutcome.MISSING,
        DeleteOutcome.PERMANENT,
    }:
        try:
            await asyncio.to_thread(service.forget_ui_message, cid, mid)
        except Exception:
            _LOG.exception(
                "Failed to forget UI message chat_id=%s message_id=%s",
                cid,
                mid,
            )
    else:
        try:
            await asyncio.to_thread(
                service.mark_ui_message_attempt,
                cid,
                mid,
                result.error or "temporary delete error",
            )
        except Exception:
            _LOG.exception(
                "Failed to mark UI message attempt chat_id=%s message_id=%s",
                cid,
                mid,
            )
    return result


async def track_and_delete_message(
    bot: Bot,
    service: Any,
    *,
    admin_id: int,
    chat_id: int,
    message_id: int,
    kind: str = "input",
    clear_markup: bool = False,
) -> DeleteResult:
    try:
        await asyncio.to_thread(
            service.track_ui_message,
            admin_id=int(admin_id),
            chat_id=int(chat_id),
            message_id=int(message_id),
            kind=kind,
        )
    except Exception:
        _LOG.exception(
            "Failed to track input UI message chat_id=%s message_id=%s",
            chat_id,
            message_id,
        )
    return await delete_tracked_message(
        bot,
        service,
        int(chat_id),
        int(message_id),
        clear_markup=clear_markup,
    )


TimerKey = tuple[Any, ...]


class FlowTimers:
    def __init__(self) -> None:
        self._tasks: dict[TimerKey, asyncio.Task[None]] = {}

    def arm(
        self,
        key: TimerKey,
        timeout_s: float,
        callback: Callable[[], Awaitable[None] | None],
    ) -> None:
        self.cancel(key)
        task: asyncio.Task[None]

        async def _runner() -> None:
            try:
                await asyncio.sleep(max(0.0, float(timeout_s)))
                if self._tasks.get(key) is task:
                    self._tasks.pop(key, None)
                result = callback()
                if inspect.isawaitable(result):
                    await result
            except asyncio.CancelledError:
                raise
            except Exception:
                _LOG.exception("Guest payments timer failed key=%r", key)
            finally:
                if self._tasks.get(key) is task:
                    self._tasks.pop(key, None)

        task = asyncio.create_task(
            _runner(), name=f"guest-payments-timer:{key}"
        )
        self._tasks[key] = task

    def cancel(self, key: TimerKey) -> None:
        task = self._tasks.pop(key, None)
        if task is not None and not task.done():
            task.cancel()

    def cancel_admin(self, admin_id: int) -> None:
        aid = int(admin_id)
        for key in list(self._tasks):
            if key and key[0] == aid:
                self.cancel(key)

    def cancel_prefix(self, admin_id: int, kind: str) -> None:
        aid = int(admin_id)
        for key in list(self._tasks):
            if len(key) >= 2 and key[0] == aid and key[1] == kind:
                self.cancel(key)

    def active_keys(self) -> list[TimerKey]:
        return list(self._tasks)

    def is_armed(self, key: TimerKey) -> bool:
        task = self._tasks.get(key)
        return task is not None and not task.done()

    async def cancel_all(self) -> None:
        tasks = list(self._tasks.values())
        self._tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        for task in tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
