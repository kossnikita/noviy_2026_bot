from __future__ import annotations

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

_PERMANENT_BAD_REQUEST_MARKERS = (
    "chat not found",
    "chat_id is empty",
    "user not found",
    "bot was blocked",
    "can't parse entities",
)

_NOT_FOUND_MARKERS = (
    "message to delete not found",
    "message not found",
    "message can't be found",
    "message_id_invalid",
)


def is_permanent_telegram_error(exc: BaseException) -> bool:
    if isinstance(exc, TelegramForbiddenError):
        return True
    if isinstance(exc, TelegramBadRequest):
        message = str(exc).lower()
        return any(marker in message for marker in _PERMANENT_BAD_REQUEST_MARKERS)
    return False


def is_message_not_found_error(exc: BaseException) -> bool:
    message = str(exc).lower()
    return any(marker in message for marker in _NOT_FOUND_MARKERS)
