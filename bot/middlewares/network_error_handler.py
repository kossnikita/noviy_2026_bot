from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramNetworkError
from aiogram.types import TelegramObject

logger = logging.getLogger(__name__)


class NetworkErrorMiddleware(BaseMiddleware):
    """Logs expected Telegram network errors so aiogram can retry."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        try:
            return await handler(event, data)
        except TelegramNetworkError as e:
            logger.warning(
                "Network error processing update %s: %s. "
                "This is expected during network issues. Aiogram will retry.",
                getattr(event, "update_id", None),
                e,
            )
            return None
