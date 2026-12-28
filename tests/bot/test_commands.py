from __future__ import annotations

import pytest

from aiogram import Bot

from bot import commands as commands_mod
from bot.commands import configure_bot_commands, sync_chat_commands
from .fakes import FakeSession


def _set_commands_requests(session: FakeSession):
    return [
        request.method
        for request in session.requests
        if request.api_method == "setMyCommands"
    ]


@pytest.mark.asyncio
async def test_configure_bot_commands_registers_admin_scopes():
    session = FakeSession()
    bot = Bot(token="42:TEST", session=session)
    commands_mod._synced_chat_admins.clear()
    try:
        await configure_bot_commands(bot, [111, 222])
        requests = _set_commands_requests(session)
        assert len(requests) == 4
        scopes = [getattr(req.scope, "type", None) for req in requests]
        assert scopes.count("all_private_chats") == 1
        assert scopes.count("all_group_chats") == 1
        chat_scopes = {
            req.scope.chat_id: req.commands
            for req in requests
            if getattr(req.scope, "type", None) == "chat"
        }
        assert set(chat_scopes) == {111, 222}
        for chat_id in (111, 222):
            commands = {command.command for command in chat_scopes[chat_id]}
            assert "admin" in commands
    finally:
        commands_mod._synced_chat_admins.clear()
        await bot.session.close()


@pytest.mark.asyncio
async def test_sync_chat_commands_updates_admin_and_demoted_user():
    session = FakeSession()
    bot = Bot(token="42:TEST", session=session)
    commands_mod._synced_chat_admins.clear()
    try:
        await sync_chat_commands(bot, 333, True)
        requests = _set_commands_requests(session)
        assert len(requests) == 1
        admin_commands = {
            command.command for command in requests[0].commands
        }
        assert "admin" in admin_commands
        assert requests[0].scope.chat_id == 333

        await sync_chat_commands(bot, 333, True)
        assert len(_set_commands_requests(session)) == 1

        await sync_chat_commands(bot, 333, False)
        requests = _set_commands_requests(session)
        assert len(requests) == 2
        user_commands = {
            command.command for command in requests[1].commands
        }
        assert "admin" not in user_commands
        assert requests[1].scope.chat_id == 333

        # Never-admin chats are not updated.
        await sync_chat_commands(bot, 444, False)
        assert len(_set_commands_requests(session)) == 2
    finally:
        commands_mod._synced_chat_admins.clear()
        await bot.session.close()
