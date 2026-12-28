from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from aiogram import Dispatcher
from aiogram.enums import ChatType
from aiogram.methods import AnswerCallbackQuery, EditMessageText
from aiogram.types import Update

from bot.config import Config
from bot.context import BotContext
from bot.plugins.system.player.plugin import Plugin
from core.context import build_services


def _callback_update(
    update_id: int,
    *,
    user_id: int,
    chat_id: int,
    message_id: int,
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
                    "first_name": "User",
                    "username": "user",
                },
                "message": {
                    "message_id": message_id,
                    "date": 0,
                    "chat": {"id": chat_id, "type": ChatType.PRIVATE.value},
                    "text": "panel",
                },
                "chat_instance": "",
                "data": data,
            },
        }
    )


def _setup(db, admin_id: int):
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
    ctx = BotContext(
        services=services,
        config=Config(bot_token="42:TEST", admin_id=admin_id),
    )
    plugin = Plugin(ctx)
    dp = Dispatcher()
    from aiogram import Router

    r = Router()
    plugin.register_admin(r)
    dp.include_router(r)
    return dp, plugin, services


def _buttons(markup) -> list:
    if markup is None:
        return []
    return [b for row in markup.inline_keyboard for b in row]


@pytest.mark.asyncio
async def test_dj_player_callback_edits_busy_and_final_panel(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    dp, plugin, _services = _setup(db, admin_id)
    plugin._player.execute_command = AsyncMock(return_value={"type": "state"})

    await dp.feed_update(
        bot,
        _callback_update(
            1,
            user_id=admin_id,
            chat_id=700,
            message_id=5,
            data="player:cmd:next",
        ),
    )
    plugin._player.execute_command.assert_awaited_once_with("next")
    answers = [
        r.method
        for r in session.requests
        if isinstance(r.method, AnswerCallbackQuery)
    ]
    assert answers and "следующий трек" in (answers[-1].text or "")
    edits = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ]
    assert len(edits) >= 2
    busy = edits[0]
    assert "Выполняю команду" in busy.text
    assert all(b.disabled is not None for b in _buttons(busy.reply_markup))
    final = edits[-1]
    assert final.message_id == 5
    assert "Пульт управления оверлеем" in final.text
    assert "Выполняю команду" not in final.text
    assert any(
        b.callback_data == "admin:menu"
        for b in _buttons(final.reply_markup)
    )


@pytest.mark.asyncio
async def test_non_dj_player_callback_is_denied(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    dp, plugin, _services = _setup(db, admin_id)
    plugin._player.execute_command = AsyncMock()

    await dp.feed_update(
        bot,
        _callback_update(
            2,
            user_id=123,
            chat_id=701,
            message_id=6,
            data="player:cmd:play",
        ),
    )
    plugin._player.execute_command.assert_not_awaited()
    answers = [
        r.method
        for r in session.requests
        if isinstance(r.method, AnswerCallbackQuery)
    ]
    assert answers and "Недостаточно прав" in (answers[-1].text or "")
    assert answers[-1].show_alert is True
    assert not [
        r for r in session.requests if isinstance(r.method, EditMessageText)
    ]


def test_player_panel_renders_localized_state_and_no_typo(
    db, admin_id
):
    dp, plugin, _services = _setup(db, admin_id)
    text = plugin.render_text(
        {
            "current": {"artist": "A & B", "name": "Song"},
            "playing": True,
            "playlist": [{"spotify_id": "1"}],
        }
    )
    assert "A &amp; B" in text
    assert "Играет" in text
    assert "Треков в плейлисте: 1" in text
    labels = [b.text for b in _buttons(plugin.keyboard())]
    assert "⏮ Предыдущий" in labels
    assert not any("Предыдующий" in label for label in labels)
