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
        admin_id=admin_id,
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
