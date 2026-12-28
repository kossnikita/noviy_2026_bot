import pytest
from aiogram import Dispatcher, Router
from aiogram.enums import ChatType
from aiogram.methods import SendMessage
from aiogram.types import Update

from bot.config import Config
from bot.context import BotContext
from bot.plugins.system.tracks.plugin import Plugin
from core.context import build_services


def _update(update_id: int, user_id: int, chat_id: int, text: str) -> Update:
    return Update.model_validate(
        {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "date": 0,
                "chat": {"id": chat_id, "type": ChatType.PRIVATE.value},
                "from": {
                    "id": user_id,
                    "is_bot": False,
                    "first_name": "User",
                    "username": "user",
                },
                "text": text,
            },
        }
    )


@pytest.mark.asyncio
async def test_tracks_plugin_track_and_mytracks_handlers(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    ctx = BotContext(
        services=services,
        config=Config(bot_token="42:TEST", admin_id=admin_id),
    )
    plugin = Plugin(ctx)
    dp = Dispatcher()
    user_router = Router()
    plugin.register_user(user_router)
    dp.include_router(user_router)

    await dp.feed_update(bot, _update(1, 100, 100, "/track"))
    await dp.feed_update(bot, _update(2, 100, 100, "/mytracks"))

    texts = [
        req.method.text
        for req in session.requests
        if isinstance(req.method, SendMessage)
    ]
    assert any("Отправьте ссылку Spotify" in t for t in texts)
    assert any("У вас пока нет добавленных треков" in t for t in texts)


@pytest.mark.asyncio
async def test_tracks_pause_blocks_new_tracks_but_keeps_my_tracks(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    services.settings.set_tracks_accepting_enabled(False)
    services.tracks.create_track(
        spotify_id="sp-paused-existing",
        name="Existing Song",
        artist="Artist",
        url=None,
        added_by=100,
    )
    ctx = BotContext(
        services=services,
        config=Config(bot_token="42:TEST", admin_id=admin_id),
    )
    plugin = Plugin(ctx)
    dp = Dispatcher()
    user_router = Router()
    plugin.register_user(user_router)
    dp.include_router(user_router)

    await dp.feed_update(bot, _update(1, 100, 100, "/track"))
    await dp.feed_update(bot, _update(2, 100, 100, "/mytracks"))

    texts = [
        req.method.text or ""
        for req in session.requests
        if isinstance(req.method, SendMessage)
    ]
    assert any("Приём новых треков приостановлен" in text for text in texts)
    assert any("Existing Song" in text for text in texts)
    assert not any("Отправьте ссылку Spotify" in text for text in texts)
    assert services.settings.is_tracks_closed() == (False, None)


@pytest.mark.asyncio
async def test_tracks_list_admin_only_shows_track_author_and_time(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    services.users.create_user(
        user_id=101,
        username="alice",
        first_name="Alice",
        last_name="Smith",
        is_admin=False,
        is_blacklisted=False,
    )
    services.tracks.create_track(
        spotify_id="sp-track-1",
        name="Song A",
        artist="Artist A",
        url="https://open.spotify.com/track/sp-track-1",
        added_by=101,
    )
    ctx = BotContext(
        services=services,
        config=Config(bot_token="42:TEST", admin_id=admin_id),
    )
    if not services.users.exists(admin_id):
        services.users.create_user(
            user_id=admin_id,
            username="admin",
            first_name="Admin",
            last_name=None,
            is_admin=True,
            is_blacklisted=False,
        )
    plugin = Plugin(ctx)
    dp = Dispatcher()
    admin_router = Router()
    plugin.register_admin(admin_router)
    dp.include_router(admin_router)

    await dp.feed_update(bot, _update(1, 100, 100, "/tracks_list"))
    assert not any(
        isinstance(r.method, SendMessage) and r.method.chat_id == 100
        for r in session.requests
    )

    await dp.feed_update(
        bot, _update(2, admin_id, admin_id, "/tracks_list")
    )
    texts = [
        req.method.text or ""
        for req in session.requests
        if isinstance(req.method, SendMessage)
        and req.method.chat_id == admin_id
    ]
    assert len(texts) == 1
    text = texts[0]
    assert "Список треков" in text
    assert "всего: 1" in text
    assert "Artist A — Song A" in text
    assert "@alice" in text
    assert "Alice Smith" in text
    assert "<tg-time unix=" in text
