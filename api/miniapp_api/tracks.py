from __future__ import annotations

import logging
import time

from fastapi import APIRouter, HTTPException, Query, Request

from api.deps import ServicesDep
from api.miniapp_api.common import (
    require_admin,
    settings_out,
    settings_snapshot,
)
from api.schemas import (
    MiniAppAccessPatch,
    MiniAppTrackOut,
    MiniAppTrackPage,
    MiniAppTrackSettingsOut,
    MiniAppTrackSettingsPatch,
)
from core.services import TrackSettingsPatch

logger = logging.getLogger("api.miniapp")
router = APIRouter()


@router.get("/tracks", response_model=MiniAppTrackPage)
def list_tracks(
    request: Request,
    services: ServicesDep,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> MiniAppTrackPage:
    require_admin(request)
    page = services.admin.list_tracks(
        limit=limit, offset=offset, order="desc"
    )
    return MiniAppTrackPage(
        items=[MiniAppTrackOut.model_validate(item) for item in page.items],
        total=page.total,
    )


@router.get("/tracks/settings", response_model=MiniAppTrackSettingsOut)
def get_track_settings(
    request: Request, services: ServicesDep
) -> MiniAppTrackSettingsOut:
    require_admin(request)
    return settings_snapshot(services.settings, now_ts=int(time.time()))


@router.patch("/tracks/settings", response_model=MiniAppTrackSettingsOut)
def patch_track_settings(
    payload: MiniAppTrackSettingsPatch,
    request: Request,
    services: ServicesDep,
) -> MiniAppTrackSettingsOut:
    actor = require_admin(request)
    fields = set(payload.model_fields_set)
    if not fields:
        raise HTTPException(status_code=422, detail="No fields to update")
    patch_kwargs: dict = {}
    if "max_tracks_per_user" in fields:
        if payload.max_tracks_per_user is None:
            raise HTTPException(status_code=422, detail="value must be >= 0")
        patch_kwargs["max_tracks_per_user"] = payload.max_tracks_per_user
    if "max_track_duration_ms" in fields:
        if payload.max_track_duration_ms is None:
            raise HTTPException(status_code=422, detail="value must be > 0")
        patch_kwargs["max_track_duration_ms"] = payload.max_track_duration_ms
    if "tracks_close_at_ts" in fields:
        patch_kwargs["tracks_close_at_ts"] = payload.tracks_close_at_ts

    snapshot = services.settings.apply_track_settings(
        TrackSettingsPatch(**patch_kwargs),
        fallback_max_tracks=0,
        now_ts=int(time.time()),
    )
    logger.info(
        "MiniApp track settings updated actor_id=%s fields=%s",
        actor.id,
        sorted(fields),
    )
    return settings_out(snapshot)


@router.put("/tracks/acceptance", response_model=MiniAppTrackSettingsOut)
def set_track_acceptance(
    payload: MiniAppAccessPatch,
    request: Request,
    services: ServicesDep,
) -> MiniAppTrackSettingsOut:
    actor = require_admin(request)
    services.settings.set_tracks_accepting_enabled(payload.enabled)
    logger.info(
        "MiniApp track acceptance updated actor_id=%s value=%s",
        actor.id,
        payload.enabled,
    )
    return settings_snapshot(services.settings, now_ts=int(time.time()))
