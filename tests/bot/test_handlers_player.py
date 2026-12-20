from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from aiogram.enums import ChatType
from aiogram.types import Update

from bot.config import Config
from bot.context import BotContext
from bot.plugins.system.player.plugin import Plugin
from core.context import build_services


def _update_with_callback(
    *, update_id: int, chat_id: int, user_id: int, data: str
) -> Update:
    payload = {
        "update_id": update_id,
        "callback_query": {
            "id": str(update_id),
            "from": {
                "id": user_id,
                "is_bot": False,
                "first_name": "admin",
                "username": "admin",
            },
            "message": {
                "message_id": update_id,
                "date": 0,
                "chat": {"id": chat_id, "type": ChatType.PRIVATE.value},
            },
            "chat_instance": "",
            "data": data,
        },
    }
    return Update.model_validate(payload)


def _ctx(db, admin_id: int) -> BotContext:
    services = build_services(db)
    cfg = Config(bot_token="42:TEST", admin_id=admin_id)
    return BotContext(services=services, admin_id=admin_id, config=cfg)


@pytest.mark.asyncio
async def test_admin_button_and_command(db, bot_and_session, admin_id):
    bot, session = bot_and_session
    plugin = Plugin(_ctx(db, admin_id))

    btn = plugin.admin_menu_button()
    assert isinstance(btn, tuple) and btn[1] == "player:admin"

    kb = plugin.keyboard()
    assert hasattr(kb, "inline_keyboard") and len(kb.inline_keyboard) >= 2


@pytest.mark.asyncio
async def test_admin_callback_shows_panel(db, bot_and_session, admin_id):
    bot, session = bot_and_session
    plugin = Plugin(_ctx(db, admin_id))
    kb = plugin.keyboard()
    flat = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert "player:cmd:play" in flat and "player:cmd:pause" in flat


@pytest.mark.asyncio
async def test_handle_cmd_calls_player_directly(
    db, bot_and_session, admin_id, monkeypatch
):
    bot, session = bot_and_session
    plugin = Plugin(_ctx(db, admin_id))

    fake_execute = AsyncMock(return_value=SimpleNamespace(type="state"))
    monkeypatch.setattr(plugin._player, "execute_command", fake_execute)

    result = await plugin.call_api_command("play")
    assert result == SimpleNamespace(type="state")
    fake_execute.assert_awaited_once_with("play")
