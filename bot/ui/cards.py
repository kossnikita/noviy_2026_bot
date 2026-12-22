from __future__ import annotations

import logging
from typing import Optional

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import (
    CallbackQuery,
    InaccessibleMessage,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
)

from bot.ui.formatting import DISABLED_PREVIEW

logger = logging.getLogger("bot.ui.cards")


async def safe_answer(
    cb: CallbackQuery,
    text: Optional[str] = None,
    *,
    show_alert: bool = False,
) -> None:
    try:
        await cb.answer(text, show_alert=show_alert)
    except TelegramAPIError as e:
        logger.debug("Callback answer failed: %s", e)


class Card:
    """Small adapter for editing a Telegram message in place."""

    def __init__(self, bot: Bot, chat_id: int, message_id: int) -> None:
        self.bot = bot
        self.chat_id = int(chat_id)
        self.message_id = int(message_id)

    @classmethod
    def from_message(
        cls, bot: Bot, message: Message | InaccessibleMessage
    ) -> "Card":
        return cls(bot=bot, chat_id=message.chat.id, message_id=message.message_id)

    async def edit(
        self,
        text: str,
        *,
        reply_markup: Optional[InlineKeyboardMarkup] = None,
        disable_preview: bool = True,
    ) -> bool:
        kwargs: dict = {
            "chat_id": self.chat_id,
            "message_id": self.message_id,
            "text": text,
            "reply_markup": reply_markup,
            "parse_mode": ParseMode.HTML,
        }
        if disable_preview:
            kwargs["link_preview_options"] = DISABLED_PREVIEW
        try:
            await self.bot.edit_message_text(**kwargs)
            return True
        except TelegramBadRequest as e:
            if "message is not modified" in str(e).lower():
                return True
            logger.debug(
                "Card edit failed chat_id=%s message_id=%s: %s",
                self.chat_id,
                self.message_id,
                e,
            )
            return False
        except TelegramAPIError as e:
            logger.debug(
                "Card edit failed chat_id=%s message_id=%s: %s",
                self.chat_id,
                self.message_id,
                e,
            )
            return False

    async def edit_markup(
        self, reply_markup: Optional[InlineKeyboardMarkup]
    ) -> bool:
        try:
            await self.bot.edit_message_reply_markup(
                chat_id=self.chat_id,
                message_id=self.message_id,
                reply_markup=reply_markup,
            )
            return True
        except TelegramAPIError as e:
            logger.debug(
                "Card markup edit failed chat_id=%s message_id=%s: %s",
                self.chat_id,
                self.message_id,
                e,
            )
            return False

    async def delete(self) -> bool:
        try:
            await self.bot.delete_message(
                chat_id=self.chat_id, message_id=self.message_id
            )
            return True
        except TelegramAPIError as e:
            logger.debug(
                "Card delete failed chat_id=%s message_id=%s: %s",
                self.chat_id,
                self.message_id,
                e,
            )
            return False


async def send_card(
    bot: Bot,
    chat_id: int,
    text: str,
    *,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> Card:
    message = await bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=reply_markup,
        parse_mode=ParseMode.HTML,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )
    return Card.from_message(bot, message)
