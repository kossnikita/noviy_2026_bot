from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Message

from bot.config import Config
from bot.context import BotContext
from bot.plugins.system.photos.plugin import Plugin
from core.context import build_services


def _photo_message(unique_id: str = "photo-1") -> Message:
    return Message.model_validate(
        {
            "message_id": 77,
            "date": 0,
            "chat": {"id": -100, "type": "supergroup", "title": "Party"},
            "from": {
                "id": 500,
                "is_bot": False,
                "first_name": "Guest",
                "username": "guest",
            },
            "photo": [
                {
                    "file_id": "small",
                    "file_unique_id": unique_id + "-s",
                    "width": 100,
                    "height": 100,
                },
                {
                    "file_id": "big",
                    "file_unique_id": unique_id,
                    "width": 1000,
                    "height": 1000,
                },
            ],
        }
    )


def _ctx(db, admin_id: int):
    services = build_services(db)
    cfg = Config(bot_token="42:TEST", admin_id=admin_id)
    return BotContext(services=services, admin_id=admin_id, config=cfg)


@pytest.mark.asyncio
async def test_photo_success_sets_fire_reaction_and_no_message(
    db, admin_id, monkeypatch
):
    plugin = Plugin(_ctx(db, admin_id))
    saved = SimpleNamespace(id=1, name="photo.jpg")
    monkeypatch.setattr(
        plugin._photos,
        "save_upload_path",
        lambda *args, **kwargs: saved,
    )
    bot = AsyncMock()
    bot.get_file = AsyncMock(
        return_value=SimpleNamespace(file_path="photos/a.jpg")
    )
    bot.download_file = AsyncMock()
    bot.set_message_reaction = AsyncMock()

    await plugin._on_group_photo(_photo_message(), bot)

    bot.set_message_reaction.assert_awaited_once()
    kwargs = bot.set_message_reaction.await_args.kwargs
    assert kwargs["chat_id"] == -100
    assert kwargs["message_id"] == 77
    assert kwargs["reaction"][0].emoji == "🔥"
    bot.send_message.assert_not_awaited()
    bot.edit_message_text.assert_not_awaited()


@pytest.mark.asyncio
async def test_photo_error_sets_different_reaction_and_no_message(
    db, admin_id
):
    plugin = Plugin(_ctx(db, admin_id))
    bot = AsyncMock()
    bot.get_file = AsyncMock(side_effect=RuntimeError("download failed"))
    bot.set_message_reaction = AsyncMock()

    await plugin._on_group_photo(_photo_message("photo-err"), bot)

    bot.set_message_reaction.assert_awaited_once()
    emoji = bot.set_message_reaction.await_args.kwargs["reaction"][0].emoji
    assert emoji == "❌"
    assert emoji != "🔥"
    bot.send_message.assert_not_awaited()
    bot.edit_message_text.assert_not_awaited()


@pytest.mark.asyncio
async def test_photo_duplicate_is_silent(db, admin_id, monkeypatch):
    plugin = Plugin(_ctx(db, admin_id))
    monkeypatch.setattr(
        plugin._photos,
        "save_upload_path",
        lambda *args, **kwargs: SimpleNamespace(id=1, name="photo.jpg"),
    )
    bot = AsyncMock()
    bot.get_file = AsyncMock(
        return_value=SimpleNamespace(file_path="photos/a.jpg")
    )
    bot.download_file = AsyncMock()
    bot.set_message_reaction = AsyncMock()

    msg = _photo_message("dupe")
    await plugin._on_group_photo(msg, bot)
    await plugin._on_group_photo(msg, bot)

    bot.set_message_reaction.assert_awaited_once()
    bot.send_message.assert_not_awaited()
