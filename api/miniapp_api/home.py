from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Request

from api.deps import ServicesDep
from api.finance_common import finance_overview
from api.miniapp_api.common import require_admin
from api.schemas import (
    MiniAppAccessOut,
    MiniAppAccessPatch,
    MiniAppOverviewOut,
    MiniAppTracksSummaryOut,
    MiniAppUserOut,
    MiniAppUsersSummaryOut,
)

logger = logging.getLogger("api.miniapp")
router = APIRouter()


def _access_out(services: ServicesDep) -> MiniAppAccessOut:
    return MiniAppAccessOut(
        allow_new_users=services.settings.is_new_users_allowed(),
        guest_features_enabled=services.settings.is_guest_features_enabled(),
    )


@router.get("/me", response_model=MiniAppUserOut)
def get_me(request: Request) -> MiniAppUserOut:
    user = require_admin(request)
    return MiniAppUserOut(
        id=int(user.id),
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        is_admin=True,
    )


@router.get("/overview", response_model=MiniAppOverviewOut)
def get_overview(
    request: Request, services: ServicesDep
) -> MiniAppOverviewOut:
    require_admin(request)
    snapshot = services.settings.get_track_settings(
        fallback_max_tracks=0, now_ts=int(time.time())
    )
    counts = services.users.counts()
    page = services.admin.list_tracks(limit=1, offset=0, order="desc")
    return MiniAppOverviewOut(
        access=_access_out(services),
        users=MiniAppUsersSummaryOut(
            total=counts.total,
            admins=counts.admins,
            banned=counts.banned,
        ),
        tracks=MiniAppTracksSummaryOut(
            total=page.total,
            accepting_enabled=snapshot.tracks_accepting_enabled,
            accepting=snapshot.tracks_accepting,
            closed=snapshot.tracks_closed,
            close_at_ts=snapshot.tracks_close_at_ts,
            max_tracks_per_user=snapshot.max_tracks_per_user,
            max_track_duration_ms=snapshot.max_track_duration_ms,
        ),
        finance=finance_overview(services),
    )


@router.put("/access/new-users", response_model=MiniAppAccessOut)
def set_new_users_access(
    payload: MiniAppAccessPatch,
    request: Request,
    services: ServicesDep,
) -> MiniAppAccessOut:
    actor = require_admin(request)
    services.settings.set_new_users_allowed(payload.enabled)
    logger.info(
        "MiniApp access updated actor_id=%s field=allow_new_users value=%s",
        actor.id,
        payload.enabled,
    )
    return _access_out(services)


@router.put("/access/guest-features", response_model=MiniAppAccessOut)
def set_guest_features_access(
    payload: MiniAppAccessPatch,
    request: Request,
    services: ServicesDep,
) -> MiniAppAccessOut:
    actor = require_admin(request)
    services.settings.set_guest_features_enabled(payload.enabled)
    logger.info(
        "MiniApp access updated actor_id=%s field=guest_features_enabled value=%s",
        actor.id,
        payload.enabled,
    )
    return _access_out(services)
