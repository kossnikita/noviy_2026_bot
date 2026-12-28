from __future__ import annotations

import logging
import time

from fastapi import APIRouter, HTTPException, Query, Request

from api.deps import ServicesDep
from api.schemas import (
    MiniAppTrackOut,
    MiniAppTrackPage,
    MiniAppTrackSettingsOut,
    MiniAppTrackSettingsPatch,
    MiniAppUserOut,
)
from core.env import get_env
from core.services import TrackSettingsPatch

logger = logging.getLogger("api.miniapp")

router = APIRouter(prefix="/miniapp", tags=["miniapp"])


def _event_timezone() -> str:
    return ((get_env("EVENT_TIMEZONE") or "UTC").strip() or "UTC")


def _settings_out(snapshot) -> MiniAppTrackSettingsOut:
    return MiniAppTrackSettingsOut(
        max_tracks_per_user=snapshot.max_tracks_per_user,
        max_track_duration_ms=snapshot.max_track_duration_ms,
        tracks_close_at_ts=snapshot.tracks_close_at_ts,
        tracks_closed=snapshot.tracks_closed,
        event_timezone=_event_timezone(),
    )


@router.get("/me", response_model=MiniAppUserOut)
def get_me(request: Request) -> MiniAppUserOut:
    validation = getattr(request.state, "miniapp_auth", None)
    user = getattr(validation, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return MiniAppUserOut(
        id=int(user.id),
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        is_admin=True,
    )


@router.get("/tracks", response_model=MiniAppTrackPage)
def list_tracks(
    services: ServicesDep,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> MiniAppTrackPage:
    page = services.admin.list_tracks(
        limit=limit, offset=offset, order="desc"
    )
    return MiniAppTrackPage(
        items=[
            MiniAppTrackOut.model_validate(item) for item in page.items
        ],
        total=page.total,
    )


@router.get("/tracks/settings", response_model=MiniAppTrackSettingsOut)
def get_track_settings(services: ServicesDep) -> MiniAppTrackSettingsOut:
    snapshot = services.settings.get_track_settings(
        fallback_max_tracks=0, now_ts=int(time.time())
    )
    return _settings_out(snapshot)


@router.patch("/tracks/settings", response_model=MiniAppTrackSettingsOut)
def patch_track_settings(
    payload: MiniAppTrackSettingsPatch,
    request: Request,
    services: ServicesDep,
) -> MiniAppTrackSettingsOut:
    fields = set(payload.model_fields_set)
    if not fields:
        raise HTTPException(
            status_code=422, detail="No fields to update"
        )
    patch_kwargs: dict = {}
    if "max_tracks_per_user" in fields:
        if payload.max_tracks_per_user is None:
            raise HTTPException(
                status_code=422, detail="value must be >= 0"
            )
        patch_kwargs["max_tracks_per_user"] = payload.max_tracks_per_user
    if "max_track_duration_ms" in fields:
        if payload.max_track_duration_ms is None:
            raise HTTPException(
                status_code=422, detail="value must be > 0"
            )
        patch_kwargs["max_track_duration_ms"] = (
            payload.max_track_duration_ms
        )
    if "tracks_close_at_ts" in fields:
        patch_kwargs["tracks_close_at_ts"] = payload.tracks_close_at_ts

    snapshot = services.settings.apply_track_settings(
        TrackSettingsPatch(**patch_kwargs),
        fallback_max_tracks=0,
        now_ts=int(time.time()),
    )
    validation = getattr(request.state, "miniapp_auth", None)
    user = getattr(validation, "user", None)
    logger.info(
        "MiniApp track settings updated actor_id=%s fields=%s",
        getattr(user, "id", None),
        sorted(fields),
    )
    return _settings_out(snapshot)
