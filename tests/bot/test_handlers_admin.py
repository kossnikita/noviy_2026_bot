import pytest

from aiogram import Dispatcher
from aiogram.enums import ChatType
from aiogram.methods import SendMessage
from aiogram.types import Update

from bot.routers.admin import setup_admin_router
from core.context import build_services


def _update_with_message(
    *,
    update_id: int,
    chat_id: int,
    user_id: int,
    text: str,
    username: str = "admin",
    first_name: str = "Admin",
    chat_type: str = "private",
) -> Update:
    payload = {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": 0,
            "chat": {"id": chat_id, "type": chat_type},
            "from": {
                "id": user_id,
                "is_bot": False,
                "first_name": first_name,
                "username": username,
            },
            "text": text,
        },
    }
    return Update.model_validate(payload)


@pytest.mark.asyncio
async def test_toggle_new_users_admin_only(db, bot_and_session, admin_id):
    bot, session = bot_and_session

    services = build_services(db)
    users = services.users
    chats = services.chats
    settings = services.settings
    blacklist = services.blacklist

    if not users.exists(admin_id):
        users.create_user(
            user_id=admin_id,
            username="admin",
            first_name="Admin",
            last_name=None,
            is_admin=True,
            is_blacklisted=False,
        )

    router = setup_admin_router(users, chats, blacklist, settings)
    dp = Dispatcher()
    dp.include_router(router)

    upd = _update_with_message(
        update_id=10,
        chat_id=500,
        user_id=123,
        text="/toggle_new_users",
        chat_type=ChatType.PRIVATE.value,
    )
    await dp.feed_update(bot, upd)
    assert not any(
        isinstance(r.method, SendMessage) and r.method.chat_id == 500
        for r in session.requests
    )

    upd2 = _update_with_message(
        update_id=11,
        chat_id=501,
        user_id=admin_id,
        text="/toggle_new_users",
        chat_type=ChatType.PRIVATE.value,
    )
    await dp.feed_update(bot, upd2)

    assert settings.get("allow_new_users", "1") in {"0", "1"}
    assert any(
        isinstance(r.method, SendMessage)
        and r.method.chat_id == 501
        and "Автодобавление" in (r.method.text or "")
        for r in session.requests
    )


@pytest.mark.asyncio
async def test_blacklist_add_marks_users_atomically(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session

    services = build_services(db)
    users = services.users
    chats = services.chats
    settings = services.settings
    blacklist = services.blacklist

    users.create_user(
        user_id=42,
        username="BadGuy",
        first_name="Bad",
        last_name=None,
        is_admin=False,
        is_blacklisted=False,
    )
    if not users.exists(admin_id):
        users.create_user(
            user_id=admin_id,
            username="admin",
            first_name="Admin",
            last_name=None,
            is_admin=True,
            is_blacklisted=False,
        )

    router = setup_admin_router(users, chats, blacklist, settings)
    dp = Dispatcher()
    dp.include_router(router)

    upd = _update_with_message(
        update_id=12,
        chat_id=502,
        user_id=admin_id,
        text="/blacklist_add @badguy note",
        chat_type=ChatType.PRIVATE.value,
    )
    await dp.feed_update(bot, upd)

    assert blacklist.matches("badguy") is True
    assert users.get(42).is_blacklisted is True
    assert any(
        isinstance(r.method, SendMessage)
        and r.method.chat_id == 502
        and "Обновлено записей пользователей: 1" in (r.method.text or "")
        for r in session.requests
    )


@pytest.mark.asyncio
async def test_admin_access_uses_is_admin_and_replies_to_actor(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session

    services = build_services(db)
    users = services.users
    chats = services.chats
    settings = services.settings
    blacklist = services.blacklist

    users.create_user(
        user_id=admin_id,
        username="owner",
        first_name="Owner",
        last_name=None,
        is_admin=False,
        is_blacklisted=False,
    )
    router = setup_admin_router(users, chats, blacklist, settings)
    dp = Dispatcher()
    dp.include_router(router)

    before = settings.get("allow_new_users", "1")
    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=20,
            chat_id=700,
            user_id=admin_id,
            text="/toggle_new_users",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    assert settings.get("allow_new_users", "1") == before
    assert not any(
        isinstance(r.method, SendMessage) and r.method.chat_id == 700
        for r in session.requests
    )

    users.create_user(
        user_id=777,
        username="helper",
        first_name="Helper",
        last_name=None,
        is_admin=True,
        is_blacklisted=False,
    )
    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=21,
            chat_id=701,
            user_id=777,
            text="/toggle_new_users",
            username="helper",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    assert settings.get("allow_new_users", "1") != before
    assert any(
        isinstance(r.method, SendMessage)
        and r.method.chat_id == 701
        and "Автодобавление" in (r.method.text or "")
        for r in session.requests
    )
