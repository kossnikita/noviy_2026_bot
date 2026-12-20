from __future__ import annotations

from bot.app import create_bot
from bot.config import Config, load_config
from bot.context import BotContext
from core.context import build_services


def test_config_defaults_to_local_bot_api(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "42:TEST")
    monkeypatch.setenv("ADMIN_ID", "1")
    monkeypatch.delenv("TELEGRAM_API_BASE_URL", raising=False)
    cfg = load_config()
    assert cfg.telegram_api_base_url == "http://telegram-bot-api:8081"
    assert "api.telegram.org" not in cfg.telegram_api_base_url

    monkeypatch.setenv("TELEGRAM_API_BASE_URL", "http://local-api:9000/")
    cfg2 = load_config()
    assert cfg2.telegram_api_base_url == "http://local-api:9000/"


def test_create_bot_uses_configured_local_api(db):
    services = build_services(db)
    cfg = Config(
        bot_token="42:TEST",
        admin_id=1,
        telegram_api_base_url="http://telegram-bot-api:8081",
    )
    ctx = BotContext(services=services, admin_id=1, config=cfg)
    bot = create_bot(ctx)
    try:
        assert (
            bot.session.api.base
            == "http://telegram-bot-api:8081/bot{token}/{method}"
        )
        assert (
            bot.session.api.file
            == "http://telegram-bot-api:8081/file/bot{token}/{path}"
        )
    finally:
        import asyncio

        asyncio.run(bot.session.close())
