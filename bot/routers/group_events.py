import asyncio
import logging
from aiogram import Router, F
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.types import Message
from aiogram.types import ChatMemberUpdated
from aiogram.enums import ChatType

from core.services import ChatService, UserService


def setup_group_router(chat_repo: ChatService, user_repo: UserService) -> Router:
    router = Router(name="group")
    logger = logging.getLogger("group")
    logger.info("Group router initialized")

    async def _record_user(user) -> None:
        if user is None:
            return
        try:
            await asyncio.to_thread(
                user_repo.record_seen_user,
                int(user.id),
                getattr(user, "username", None),
                getattr(user, "first_name", None),
                getattr(user, "last_name", None),
            )
        except Exception:
            logger.exception(
                "Failed to record seen user id=%s", getattr(user, "id", None)
            )

    @router.chat_member()
    async def on_chat_member(update: ChatMemberUpdated):
        chat = update.chat
        if chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
            await asyncio.to_thread(
                chat_repo.upsert_chat,
                chat.id,
                str(chat.type),
                chat.title,
            )
            seen: set[int] = set()
            for user in (
                update.from_user,
                getattr(update.old_chat_member, "user", None),
                getattr(update.new_chat_member, "user", None),
            ):
                if user is None or user.id in seen:
                    continue
                seen.add(user.id)
                await _record_user(user)
            logger.info(
                "Known group updated: id=%s title=%s",
                chat.id,
                getattr(chat, "title", None),
            )

    @router.message(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
    async def on_group_message(msg: Message):
        chat = msg.chat
        await asyncio.to_thread(
            chat_repo.upsert_chat,
            chat.id,
            str(chat.type),
            chat.title,
        )
        logger.debug(
            "Group message: chat_id=%s type=%s msg_id=%s user_id=%s has_text=%s has_photo=%s",
            getattr(chat, "id", None),
            getattr(chat, "type", None),
            getattr(msg, "message_id", None),
            getattr(getattr(msg, "from_user", None), "id", None),
            bool(getattr(msg, "text", None)),
            bool(getattr(msg, "photo", None)),
        )
        if msg.from_user:
            await _record_user(msg.from_user)

        raise SkipHandler()

    return router
