import pytest

from aiogram import Dispatcher
from aiogram.enums import ChatType
from aiogram.methods import SendMessage
from aiogram.types import Update

from bot.middlewares.registration_required import (
    RegistrationRequiredMiddleware,
)
from bot.routers.common import setup_common_router
from core.context import build_services


def _update_with_message(
    *,
    update_id: int,
    chat_id: int,
    user_id: int,
    text: str,
    username: str = "alice",
    first_name: str = "Alice",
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
async def test_start_registers_new_user_when_allowed(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session

    services = build_services(db)
    users = services.users
    settings = services.settings
    blacklist = services.blacklist

    router = setup_common_router(users, admin_id, settings, blacklist)
    dp = Dispatcher()
    dp.message.middleware(RegistrationRequiredMiddleware(users))
    dp.include_router(router)

    upd = _update_with_message(
        update_id=1,
        chat_id=100,
        user_id=200,
        text="/start",
        username="alice",
        chat_type=ChatType.PRIVATE.value,
    )

    await dp.feed_update(bot, upd)

    assert users.exists(200) is True
    assert any(
        isinstance(r.method, SendMessage)
        and r.method.chat_id == 100
        and (r.method.text or "").startswith("Добро")
        for r in session.requests
    )


@pytest.mark.asyncio
async def test_start_rejects_new_user_when_disabled(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session

    services = build_services(db)
    users = services.users
    settings = services.settings
    blacklist = services.blacklist

    settings.set("allow_new_users", "0")

    router = setup_common_router(users, admin_id, settings, blacklist)
    dp = Dispatcher()
    dp.message.middleware(RegistrationRequiredMiddleware(users))
    dp.include_router(router)

    upd = _update_with_message(
        update_id=2,
        chat_id=101,
        user_id=201,
        text="/start",
        username="bob",
        chat_type=ChatType.PRIVATE.value,
    )

    await dp.feed_update(bot, upd)

    assert users.exists(201) is False
    assert any(
        isinstance(r.method, SendMessage)
        and r.method.chat_id == 101
        and "Регистрация новых пользователей" in (r.method.text or "")
        for r in session.requests
    )


@pytest.mark.asyncio
async def test_start_blocks_blacklisted_user(db, bot_and_session, admin_id):
    bot, session = bot_and_session

    services = build_services(db)
    users = services.users
    settings = services.settings
    blacklist = services.blacklist

    blacklist.add("@badguy")

    router = setup_common_router(users, admin_id, settings, blacklist)
    dp = Dispatcher()
    dp.message.middleware(RegistrationRequiredMiddleware(users))
    dp.include_router(router)

    upd = _update_with_message(
        update_id=3,
        chat_id=102,
        user_id=202,
        text="/start",
        username="badguy",
        chat_type=ChatType.PRIVATE.value,
    )

    await dp.feed_update(bot, upd)

    assert users.exists(202) is True
    assert any(
        isinstance(r.method, SendMessage)
        and r.method.chat_id == 102
        and "отказано" in (r.method.text or "").lower()
        for r in session.requests
    )


@pytest.mark.asyncio
async def test_menu_requires_registration(db, bot_and_session, admin_id):
    bot, session = bot_and_session

    services = build_services(db)
    users = services.users
    settings = services.settings
    blacklist = services.blacklist

    router = setup_common_router(users, admin_id, settings, blacklist)
    dp = Dispatcher()
    dp.message.middleware(RegistrationRequiredMiddleware(users))
    dp.include_router(router)

    upd = _update_with_message(
        update_id=4,
        chat_id=103,
        user_id=203,
        text="/menu",
        username="newbie",
        chat_type=ChatType.PRIVATE.value,
    )
    await dp.feed_update(bot, upd)

    assert users.exists(203) is False
    assert any(
        isinstance(r.method, SendMessage)
        and r.method.chat_id == 103
        and "/start" in (r.method.text or "")
        for r in session.requests
    )


@pytest.mark.asyncio
async def test_start_help_and_menu_offer_clear_navigation(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    if not services.users.exists(admin_id):
        services.users.create_user(
            user_id=admin_id,
            username="admin",
            first_name="Admin",
            last_name=None,
            is_admin=True,
            is_blacklisted=False,
        )
    router = setup_common_router(
        services.users,
        admin_id,
        services.settings,
        services.blacklist,
    )
    dp = Dispatcher()
    dp.include_router(router)

    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=20,
            chat_id=110,
            user_id=210,
            text="/start",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    start_msg = [
        r.method
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == 110
    ][-1]
    start_cb = [
        b.callback_data
        for row in start_msg.reply_markup.inline_keyboard
        for b in row
    ]
    assert "tracks:menu" in start_cb
    assert "tracks:my" in start_cb
    assert "Добро пожаловать" in start_msg.text

    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=21,
            chat_id=110,
            user_id=210,
            text="/help",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    help_msg = [
        r.method
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == 110
    ][-1]
    assert "/track" in help_msg.text
    assert "Команды администратора" not in help_msg.text

    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=22,
            chat_id=111,
            user_id=admin_id,
            text="/help",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    admin_help = [
        r.method
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == 111
    ][-1]
    assert "Команды администратора" in admin_help.text
    assert "/admin" in admin_help.text

    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=23,
            chat_id=111,
            user_id=admin_id,
            text="/menu",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    menu_msg = [
        r.method
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == 111
    ][-1]
    assert "пусто" not in menu_msg.text.lower()
    menu_cb = [
        b.callback_data
        for row in menu_msg.reply_markup.inline_keyboard
        for b in row
    ]
    assert "admin:menu" in menu_cb


@pytest.mark.asyncio
async def test_admin_notification_escapes_user_name(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    if not services.users.exists(admin_id):
        services.users.create_user(
            user_id=admin_id,
            username="admin",
            first_name="Admin",
            last_name=None,
            is_admin=True,
            is_blacklisted=False,
        )
    router = setup_common_router(
        services.users,
        admin_id,
        services.settings,
        services.blacklist,
    )
    dp = Dispatcher()
    dp.include_router(router)

    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=30,
            chat_id=120,
            user_id=220,
            text="/start",
            username="a<b",
            first_name="A & B",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    admin_msgs = [
        r.method.text
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == admin_id
    ]
    assert admin_msgs
    assert "A &amp; B" in admin_msgs[-1]
    assert "a&lt;b" in admin_msgs[-1]


@pytest.mark.asyncio
async def test_start_bootstraps_admin_id_and_restores_flag(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    router = setup_common_router(
        services.users,
        admin_id,
        services.settings,
        services.blacklist,
    )
    dp = Dispatcher()
    dp.message.middleware(RegistrationRequiredMiddleware(services.users))
    dp.include_router(router)

    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=40,
            chat_id=admin_id,
            user_id=admin_id,
            text="/start",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    assert services.users.is_admin(admin_id) is True
    start_msg = [
        r.method
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == admin_id
    ][-1]
    start_cb = [
        b.callback_data
        for row in start_msg.reply_markup.inline_keyboard
        for b in row
    ]
    assert "admin:menu" in start_cb

    services.users.update_user(admin_id, is_admin=False)
    assert services.users.is_admin(admin_id) is False

    session.requests.clear()
    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=41,
            chat_id=admin_id,
            user_id=admin_id,
            text="/help",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    help_msg = [
        r.method
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == admin_id
    ][-1]
    assert "Команды администратора" not in help_msg.text

    # Any /start from ADMIN_ID restores is_admin=True.
    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=42,
            chat_id=admin_id,
            user_id=admin_id,
            text="/start",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    assert services.users.is_admin(admin_id) is True

    # A regular user is not promoted.
    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=43,
            chat_id=555,
            user_id=555,
            text="/start",
            username="regular",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    assert services.users.is_admin(555) is False


@pytest.mark.asyncio
async def test_is_admin_user_gets_admin_menu_without_admin_id(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    services.users.create_user(
        user_id=777,
        username="helper",
        first_name="Helper",
        last_name=None,
        is_admin=True,
        is_blacklisted=False,
    )
    router = setup_common_router(
        services.users,
        admin_id,
        services.settings,
        services.blacklist,
    )
    dp = Dispatcher()
    dp.include_router(router)

    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=50,
            chat_id=777,
            user_id=777,
            text="/help",
            username="helper",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    help_msg = [
        r.method
        for r in session.requests
        if isinstance(r.method, SendMessage) and r.method.chat_id == 777
    ][-1]
    assert "Команды администратора" in help_msg.text

    await dp.feed_update(
        bot,
        _update_with_message(
            update_id=51,
            chat_id=777,
            user_id=777,
            text="/menu",
            username="helper",
            chat_type=ChatType.PRIVATE.value,
        ),
    )
    menu_msg = [
        r.method
        for r in session.requests
        if isinstance(r.method, SendMessage) and r.method.chat_id == 777
    ][-1]
    menu_cb = [
        b.callback_data
        for row in menu_msg.reply_markup.inline_keyboard
        for b in row
    ]
    assert "admin:menu" in menu_cb
