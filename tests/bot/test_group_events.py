import pytest

from aiogram import Dispatcher
from aiogram.types import Update

from bot.routers.group_events import setup_group_router
from core.context import build_services


def _group_message_update(
    *,
    update_id: int,
    chat_id: int,
    user_id: int,
    text: str = "hello",
    username: str = "bob",
    first_name: str = "Bob",
) -> Update:
    return Update.model_validate(
        {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "date": 0,
                "chat": {
                    "id": chat_id,
                    "type": "supergroup",
                    "title": "Test group",
                },
                "from": {
                    "id": user_id,
                    "is_bot": False,
                    "first_name": first_name,
                    "username": username,
                },
                "text": text,
            },
        }
    )


def _chat_member_update(
    *,
    update_id: int,
    chat_id: int,
    actor_id: int,
    member_id: int,
) -> Update:
    return Update.model_validate(
        {
            "update_id": update_id,
            "chat_member": {
                "chat": {
                    "id": chat_id,
                    "type": "supergroup",
                    "title": "Test group",
                },
                "from": {
                    "id": actor_id,
                    "is_bot": False,
                    "first_name": "Actor",
                    "username": "actor",
                },
                "date": 0,
                "old_chat_member": {
                    "status": "left",
                    "user": {
                        "id": member_id,
                        "is_bot": False,
                        "first_name": "Member",
                        "username": "member",
                    },
                },
                "new_chat_member": {
                    "status": "member",
                    "user": {
                        "id": member_id,
                        "is_bot": False,
                        "first_name": "Member",
                        "username": "member",
                    },
                },
            },
        }
    )


@pytest.mark.asyncio
async def test_group_message_records_seen_user_even_when_registration_closed(
    db, bot_and_session
):
    bot, _session = bot_and_session
    services = build_services(db)
    services.settings.set("allow_new_users", "0")

    dp = Dispatcher()
    dp.include_router(setup_group_router(services.chats, services.users))

    await dp.feed_update(
        bot,
        _group_message_update(
            update_id=1,
            chat_id=-100123,
            user_id=555,
            username="bob",
        ),
    )

    user = services.users.get(555)
    assert user is not None
    assert user.username == "bob"
    assert user.is_blacklisted is False


@pytest.mark.asyncio
async def test_group_message_marks_blacklisted_seen_user(db, bot_and_session):
    bot, _session = bot_and_session
    services = build_services(db)
    services.blacklist.add("@badguy")

    dp = Dispatcher()
    dp.include_router(setup_group_router(services.chats, services.users))

    await dp.feed_update(
        bot,
        _group_message_update(
            update_id=2,
            chat_id=-100123,
            user_id=556,
            username="badguy",
        ),
    )

    user = services.users.get(556)
    assert user is not None
    assert user.is_blacklisted is True


@pytest.mark.asyncio
async def test_chat_member_update_records_actor_and_member(db, bot_and_session):
    bot, _session = bot_and_session
    services = build_services(db)

    dp = Dispatcher()
    dp.include_router(setup_group_router(services.chats, services.users))

    await dp.feed_update(
        bot,
        _chat_member_update(
            update_id=3,
            chat_id=-100123,
            actor_id=600,
            member_id=601,
        ),
    )

    assert services.users.exists(600) is True
    assert services.users.exists(601) is True
