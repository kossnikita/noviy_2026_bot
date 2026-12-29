from __future__ import annotations

from fastapi import HTTPException, Request

from api.miniapp_auth import TelegramWebAppUser
from api.schemas import MiniAppTrackSettingsOut
from core.env import get_env
from core.services import SettingsService


def event_timezone() -> str:
    return (get_env("EVENT_TIMEZONE") or "UTC").strip() or "UTC"


def settings_out(snapshot) -> MiniAppTrackSettingsOut:
    return MiniAppTrackSettingsOut(
        max_tracks_per_user=snapshot.max_tracks_per_user,
        max_track_duration_ms=snapshot.max_track_duration_ms,
        tracks_close_at_ts=snapshot.tracks_close_at_ts,
        tracks_closed=snapshot.tracks_closed,
        tracks_accepting_enabled=snapshot.tracks_accepting_enabled,
        tracks_accepting=snapshot.tracks_accepting,
        event_timezone=event_timezone(),
    )


def require_admin(request: Request) -> TelegramWebAppUser:
    validation = getattr(request.state, "miniapp_auth", None)
    user = getattr(validation, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return user


def settings_snapshot(
    settings: SettingsService, *, now_ts: int
) -> MiniAppTrackSettingsOut:
    snapshot = settings.get_track_settings(
        fallback_max_tracks=0, now_ts=now_ts
    )
    return settings_out(snapshot)
