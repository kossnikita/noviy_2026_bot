from __future__ import annotations

import asyncio
import os
import signal

import pytest

import core.runtime as runtime_mod
from bot.config import Config


class FakeBotSession:
    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


class FakeBot:
    def __init__(self):
        self.session = FakeBotSession()


class FakeDP:
    def __init__(self):
        self.poll_started = False
        self.stop_called = False

    async def start_polling(self, bot):
        self.poll_started = True
        await asyncio.Event().wait()

    async def stop_polling(self):
        self.stop_called = True


class FakeServer:
    instances: list["FakeServer"] = []

    def __init__(self, config):
        self.config = config
        self.should_exit = False
        self.install_signal_handlers = None
        FakeServer.instances.append(self)

    async def serve(self):
        while not self.should_exit:
            await asyncio.sleep(0.01)


class FailingServer(FakeServer):
    async def serve(self):
        raise RuntimeError("boom")


@pytest.mark.asyncio
async def test_runtime_stops_gracefully_on_sigterm(file_db, monkeypatch):
    fake_bot = FakeBot()
    fake_dp = FakeDP()
    FakeServer.instances.clear()

    monkeypatch.setattr(runtime_mod, "create_bot", lambda ctx: fake_bot)
    monkeypatch.setattr(runtime_mod, "setup_dispatcher", lambda ctx: fake_dp)

    async def _no_commands(bot, admin_id):
        return None

    monkeypatch.setattr(runtime_mod, "configure_bot_commands", _no_commands)
    monkeypatch.setattr(runtime_mod.uvicorn, "Server", FakeServer)

    loop = asyncio.get_running_loop()
    loop.call_later(0.05, os.kill, os.getpid(), signal.SIGTERM)

    cfg = Config(bot_token="42:TEST", admin_id=1)
    exit_code = await asyncio.wait_for(
        runtime_mod.run_runtime(cfg=cfg, db=file_db), timeout=10
    )
    assert exit_code == 0
    assert fake_dp.poll_started is True
    assert fake_dp.stop_called is True
    assert fake_bot.session.closed is True
    assert FakeServer.instances and FakeServer.instances[-1].should_exit is True


@pytest.mark.asyncio
async def test_runtime_returns_nonzero_when_component_fails(file_db, monkeypatch):
    fake_bot = FakeBot()
    fake_dp = FakeDP()

    monkeypatch.setattr(runtime_mod, "create_bot", lambda ctx: fake_bot)
    monkeypatch.setattr(runtime_mod, "setup_dispatcher", lambda ctx: fake_dp)

    async def _no_commands(bot, admin_id):
        return None

    monkeypatch.setattr(runtime_mod, "configure_bot_commands", _no_commands)
    monkeypatch.setattr(runtime_mod.uvicorn, "Server", FailingServer)

    cfg = Config(bot_token="42:TEST", admin_id=1)
    exit_code = await asyncio.wait_for(
        runtime_mod.run_runtime(cfg=cfg, db=file_db), timeout=10
    )
    assert exit_code == 1
    assert fake_dp.stop_called is True
    assert fake_bot.session.closed is True


def test_validate_config_rejects_missing_token():
    with pytest.raises(runtime_mod.RuntimeEnvError):
        runtime_mod.validate_config(Config(bot_token="", admin_id=1))
    with pytest.raises(runtime_mod.RuntimeEnvError):
        runtime_mod.validate_config(Config(bot_token="42:T", admin_id=0))
