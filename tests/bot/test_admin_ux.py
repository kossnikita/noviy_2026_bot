from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from aiogram import Dispatcher
from aiogram.enums import ChatType
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import EditMessageText, SendMessage
from aiogram.types import Update

from bot.routers.admin import setup_admin_router
from bot.routers.admin.time_utils import parse_close_time
from core.context import build_services


def _message_update(
    update_id: int,
    *,
    chat_id: int,
    user_id: int,
    text: str,
    chat_type: str = ChatType.PRIVATE.value,
) -> Update:
    return Update.model_validate(
        {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "date": 0,
                "chat": {"id": chat_id, "type": chat_type},
                "from": {
                    "id": user_id,
                    "is_bot": False,
                    "first_name": "Admin",
                    "username": "admin",
                },
                "text": text,
            },
        }
    )


def _callback_update(
    update_id: int,
    *,
    chat_id: int,
    message_id: int,
    user_id: int,
    data: str,
) -> Update:
    return Update.model_validate(
        {
            "update_id": update_id,
            "callback_query": {
                "id": str(update_id),
                "from": {
                    "id": user_id,
                    "is_bot": False,
                    "first_name": "Admin",
                    "username": "admin",
                },
                "message": {
                    "message_id": message_id,
                    "date": 0,
                    "chat": {"id": chat_id, "type": ChatType.PRIVATE.value},
                    "text": "card",
                },
                "chat_instance": "",
                "data": data,
            },
        }
    )


def _buttons(markup) -> list:
    if markup is None:
        return []
    return [button for row in markup.inline_keyboard for button in row]


def _last_sent_message_id(session, chat_id: int) -> int:
    for index in range(len(session.requests) - 1, -1, -1):
        request = session.requests[index]
        if (
            isinstance(request.method, SendMessage)
            and request.method.chat_id == chat_id
        ):
            return index + 1
    raise AssertionError("No SendMessage found")


def _dispatcher(
    services, admin_id: int, *, mini_app_url: str = ""
) -> Dispatcher:
    if not services.users.exists(admin_id):
        services.users.create_user(
            user_id=admin_id,
            username="admin",
            first_name="Admin",
            last_name=None,
            is_admin=True,
            is_blacklisted=False,
        )
    router = setup_admin_router(
        services.users,
        services.chats,
        services.blacklist,
        services.settings,
        admin_service=services.admin,
        timezone_name="Europe/Moscow",
        mini_app_url=mini_app_url,
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    return dp


@pytest.mark.asyncio
async def test_admin_panel_shows_mini_app_web_app_button(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    dp = _dispatcher(
        services,
        admin_id,
        mini_app_url="https://party.example.com/miniapp/",
    )

    await dp.feed_update(
        bot,
        _message_update(
            1, chat_id=600, user_id=admin_id, text="/admin"
        ),
    )
    dash = [
        r.method
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == 600
    ][-1]
    buttons = _buttons(dash.reply_markup)
    web_buttons = [b for b in buttons if b.web_app is not None]
    assert len(web_buttons) == 1
    assert web_buttons[0].web_app.url == (
        "https://party.example.com/miniapp/"
    )
    cbs = [b.callback_data for b in buttons if b.callback_data]
    assert "admin:toggle_users" in cbs


@pytest.mark.asyncio
async def test_admin_panel_hides_mini_app_button_without_url(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    dp = _dispatcher(services, admin_id)

    await dp.feed_update(
        bot,
        _message_update(
            1, chat_id=600, user_id=admin_id, text="/admin"
        ),
    )
    dash = [
        r.method
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == 600
    ][-1]
    buttons = _buttons(dash.reply_markup)
    assert all(b.web_app is None for b in buttons)


def test_parse_close_time_uses_event_timezone():
    now = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    parsed = parse_close_time(
        "23:00", now_utc=now, tz_name="Europe/Moscow"
    )
    assert parsed == datetime(2026, 12, 20, 20, 0, tzinfo=UTC)

    parsed_next = parse_close_time(
        "09:00", now_utc=now, tz_name="Europe/Moscow"
    )
    assert parsed_next == datetime(2026, 12, 21, 6, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_admin_dashboard_toggle_and_tracks_limit(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    dp = _dispatcher(services, admin_id)

    await dp.feed_update(
        bot,
        _message_update(
            1, chat_id=600, user_id=admin_id, text="/admin"
        ),
    )
    dash_id = _last_sent_message_id(session, 600)
    dash = session.requests[dash_id - 1].method
    assert "Админ-панель" in dash.text
    assert "Лимит треков" in dash.text
    dash_cbs = [b.callback_data for b in _buttons(dash.reply_markup)]
    assert "admin:toggle_users" in dash_cbs
    assert "admin:toggle_guest_features" in dash_cbs
    assert "admin:announce" in dash_cbs
    assert "admin:blacklist" in dash_cbs

    await dp.feed_update(
        bot,
        _callback_update(
            2,
            chat_id=600,
            message_id=dash_id,
            user_id=admin_id,
            data="admin:toggle_users",
        ),
    )
    assert services.settings.get("allow_new_users", "1") == "0"
    edited = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert edited.message_id == dash_id
    assert "выключен" in edited.text

    await dp.feed_update(
        bot,
        _callback_update(
            20,
            chat_id=600,
            message_id=dash_id,
            user_id=admin_id,
            data="admin:toggle_guest_features",
        ),
    )
    assert services.settings.get("guest_features_enabled", "1") == "0"
    edited = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert edited.message_id == dash_id
    assert "Гостевые команды и медиа: выключены" in edited.text

    await dp.feed_update(
        bot,
        _callback_update(
            3,
            chat_id=600,
            message_id=dash_id,
            user_id=admin_id,
            data="tracks:admin",
        ),
    )
    tracks_card = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert "Настройки треков" in tracks_card.text
    assert any(
        b.callback_data == "admin:limit:set:5"
        for b in _buttons(tracks_card.reply_markup)
    )

    await dp.feed_update(
        bot,
        _callback_update(
            4,
            chat_id=600,
            message_id=dash_id,
            user_id=admin_id,
            data="admin:limit:set:5",
        ),
    )
    assert services.settings.get_max_tracks_per_user(0) == 5
    updated = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert "Лимит на пользователя: 5" in updated.text


@pytest.mark.asyncio
async def test_tracks_close_confirmation_edits_card_and_sets_time(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    dp = _dispatcher(services, admin_id)
    future = datetime.now(UTC) + timedelta(hours=1)
    value = future.strftime("%Y-%m-%dT%H:%M:%SZ")

    await dp.feed_update(
        bot,
        _message_update(
            10,
            chat_id=601,
            user_id=admin_id,
            text=f"/tracks_close {value}",
        ),
    )
    card_id = _last_sent_message_id(session, 601)
    confirm_msg = session.requests[card_id - 1].method
    assert "Подтвердите закрытие" in confirm_msg.text
    confirm = next(
        b
        for b in _buttons(confirm_msg.reply_markup)
        if (b.callback_data or "").startswith("tracks:close:confirm:")
    )
    await dp.feed_update(
        bot,
        _callback_update(
            11,
            chat_id=601,
            message_id=card_id,
            user_id=admin_id,
            data=confirm.callback_data,
        ),
    )
    assert services.settings.get_tracks_close_ts() == int(
        future.replace(microsecond=0).timestamp()
    )
    edited = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert edited.message_id == card_id
    assert "Настройки треков" in edited.text
    assert not any(
        (b.callback_data or "").startswith("tracks:close:confirm:")
        for b in _buttons(edited.reply_markup)
    )

    await dp.feed_update(
        bot,
        _callback_update(
            12,
            chat_id=601,
            message_id=card_id,
            user_id=admin_id,
            data="admin:close:clear",
        ),
    )
    assert services.settings.get_tracks_close_ts() is None


@pytest.mark.asyncio
async def test_announce_panel_preview_confirm_and_copy_message(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    services.chats.upsert_chat(1001, "group", "G1")
    services.chats.upsert_chat(1002, "supergroup", "G2")
    dp = _dispatcher(services, admin_id)

    panel_id = 1
    await dp.feed_update(
        bot,
        _callback_update(
            20,
            chat_id=602,
            message_id=panel_id,
            user_id=admin_id,
            data="admin:announce",
        ),
    )
    prompt = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert "Отправьте сообщение для рассылки" in prompt.text

    await dp.feed_update(
        bot,
        _message_update(
            21,
            chat_id=602,
            user_id=admin_id,
            text="Hello & <world>",
        ),
    )
    confirm_id = _last_sent_message_id(session, 602)
    confirm_msg = session.requests[confirm_id - 1].method
    assert "Отправить это сообщение" in confirm_msg.text
    confirm = next(
        b
        for b in _buttons(confirm_msg.reply_markup)
        if b.callback_data == "admin:announce:confirm"
    )
    await dp.feed_update(
        bot,
        _callback_update(
            22,
            chat_id=602,
            message_id=confirm_id,
            user_id=admin_id,
            data=confirm.callback_data,
        ),
    )
    copied = [
        r.method
        for r in session.requests
        if getattr(r, "api_method", "") == "copyMessage"
        or r.method.__class__.__name__ == "CopyMessage"
    ]
    assert sorted(int(m.chat_id) for m in copied) == [1001, 1002]
    assert all(int(m.from_chat_id) == 602 for m in copied)
    assert all(int(m.message_id) == 21 for m in copied)
    final = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert "Отправлено: 2" in final.text
    assert "Ошибок: 0" in final.text


@pytest.mark.asyncio
async def test_announce_escapes_html_and_reports(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    services.chats.upsert_chat(1001, "group", "G1")
    dp = _dispatcher(services, admin_id)

    await dp.feed_update(
        bot,
        _message_update(
            30,
            chat_id=603,
            user_id=admin_id,
            text="/announce A & <B>",
        ),
    )
    group_msgs = [
        r.method
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == 1001
    ]
    assert group_msgs
    assert group_msgs[-1].text == "A &amp; &lt;B&gt;"
    replies = [
        r.method.text
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == 603
    ]
    assert "Отправлено в 1 чатов. Ошибок: 0." in replies[-1]


@pytest.mark.asyncio
async def test_blacklist_list_is_localized_and_escaped(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    services.blacklist.add_with_user_mark("@bad<user", "note & more")
    dp = _dispatcher(services, admin_id)

    await dp.feed_update(
        bot,
        _message_update(
            40, chat_id=604, user_id=admin_id, text="/blacklist_list"
        ),
    )
    reply = [
        r.method.text
        for r in session.requests
        if isinstance(r.method, SendMessage)
        and r.method.chat_id == 604
    ][-1]
    assert "@bad&lt;user" in reply
    assert "note &amp; more" in reply
    assert "добавлен" in reply
    assert "<tg-time" in reply


@pytest.mark.asyncio
async def test_tracks_max_duration_configured_via_admin_panel(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    dp = _dispatcher(services, admin_id)

    await dp.feed_update(
        bot,
        _callback_update(
            30,
            chat_id=600,
            message_id=700,
            user_id=admin_id,
            data="tracks:admin",
        ),
    )
    card = [
        r.method
        for r in session.requests
        if isinstance(r.method, EditMessageText)
    ][-1]
    assert "Макс. длительность трека: 4:30" in card.text
    assert any(
        b.callback_data == "admin:duration:set:270"
        for b in _buttons(card.reply_markup)
    )

    await dp.feed_update(
        bot,
        _callback_update(
            31,
            chat_id=600,
            message_id=700,
            user_id=admin_id,
            data="admin:duration:set:240",
        ),
    )
    assert services.settings.get_max_track_duration_ms() == 240000
    card = [
        r.method
        for r in session.requests
        if isinstance(r.method, EditMessageText)
    ][-1]
    assert "Макс. длительность трека: 4:00" in card.text

    await dp.feed_update(
        bot,
        _callback_update(
            32,
            chat_id=600,
            message_id=700,
            user_id=admin_id,
            data="admin:duration:custom",
        ),
    )
    prompt = [
        r.method
        for r in session.requests
        if isinstance(r.method, EditMessageText)
    ][-1]
    assert "максимальную длительность" in prompt.text

    await dp.feed_update(
        bot,
        _message_update(
            33,
            chat_id=600,
            user_id=admin_id,
            text="3:15",
        ),
    )
    assert services.settings.get_max_track_duration_ms() == 195000
    card = [
        r.method
        for r in session.requests
        if isinstance(r.method, EditMessageText)
    ][-1]
    assert "Макс. длительность трека: 3:15" in card.text
