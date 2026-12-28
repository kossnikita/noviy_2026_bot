from __future__ import annotations

from dataclasses import dataclass

from dotenv import load_dotenv

from core.env import get_env


DEFAULT_TELEGRAM_API_BASE_URL = "http://telegram-bot-api:8081"


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_id: int
    mini_app_url: str = ""
    spotify_client_id: str = ""
    spotify_client_secret: str = ""
    event_timezone: str = "UTC"
    telegram_api_base_url: str = DEFAULT_TELEGRAM_API_BASE_URL
    guest_fee_amount: str = ""
    guest_fee_currency: str = "KZT"
    guest_fee_tolerance_percent: str = "10"
    guest_fee_reminder_time: str = ""


def resolve_mini_app_url() -> str:
    explicit = (get_env("MINI_APP_URL") or "").strip()
    if explicit.startswith("https://") and len(explicit) > len("https://"):
        return explicit
    base = (get_env("PUBLIC_BASE_URL") or "").strip()
    if base.startswith("https://") and len(base) > len("https://"):
        return f"{base.rstrip('/')}/miniapp/"
    return ""


def load_config() -> Config:
    load_dotenv()
    token = get_env("BOT_TOKEN") or ""
    admin_id_raw = get_env("ADMIN_ID") or "0"
    admin_id = int(admin_id_raw) if admin_id_raw.isdigit() else 0
    return Config(
        bot_token=token,
        admin_id=admin_id,
        mini_app_url=resolve_mini_app_url(),
        spotify_client_id=get_env("SPOTIFY_CLIENT_ID") or "",
        spotify_client_secret=get_env("SPOTIFY_CLIENT_SECRET") or "",
        event_timezone=(get_env("EVENT_TIMEZONE") or "UTC").strip()
        or "UTC",
        telegram_api_base_url=(
            get_env("TELEGRAM_API_BASE_URL")
            or DEFAULT_TELEGRAM_API_BASE_URL
        ),
        guest_fee_amount=get_env("GUEST_FEE_AMOUNT") or "",
        guest_fee_currency=get_env("GUEST_FEE_CURRENCY") or "KZT",
        guest_fee_tolerance_percent=(
            get_env("GUEST_FEE_TOLERANCE_PERCENT") or "10"
        ),
        guest_fee_reminder_time=get_env("GUEST_FEE_REMINDER_TIME") or "",
    )
