from __future__ import annotations

from bot.app import create_bot
from bot.config import Config, load_config, resolve_mini_app_url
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


def test_resolve_mini_app_url(monkeypatch):
    monkeypatch.delenv("MINI_APP_URL", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    assert resolve_mini_app_url() == ""

    monkeypatch.setenv("PUBLIC_BASE_URL", "https://party.example.com/")
    assert resolve_mini_app_url() == "https://party.example.com/miniapp/"

    monkeypatch.setenv(
        "MINI_APP_URL", "https://app.example.com/custom/"
    )
    assert (
        resolve_mini_app_url() == "https://app.example.com/custom/"
    )

    # Non-HTTPS explicit URL is ignored; HTTPS public base is used instead.
    monkeypatch.setenv("MINI_APP_URL", "http://insecure.example/miniapp/")
    assert resolve_mini_app_url() == "https://party.example.com/miniapp/"

    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    assert resolve_mini_app_url() == ""

    monkeypatch.setenv("MINI_APP_URL", "http://insecure.example/miniapp/")
    assert resolve_mini_app_url() == ""


def test_create_bot_uses_configured_local_api(db):
    services = build_services(db)
    cfg = Config(
        bot_token="42:TEST",
        admin_id=1,
        telegram_api_base_url="http://telegram-bot-api:8081",
    )
    ctx = BotContext(services=services, config=cfg)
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
