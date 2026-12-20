from __future__ import annotations

import logging

from aiogram import Router

from bot.integrations.spotify_client import SpotifyClient
from bot.plugins.system.tracks.add_handlers import register_add_handlers
from bot.plugins.system.tracks.deps import TracksDeps
from bot.plugins.system.tracks.my_tracks_handlers import (
    register_my_tracks_handlers,
)
from bot.state_timeouts import StateTimeoutRegistry
from core.services import SettingsService, TracksService

_LOG = logging.getLogger("tracks")


def register_user_handlers(
    router: Router,
    *,
    settings: SettingsService,
    tracks: TracksService,
    spotify: SpotifyClient,
    timeouts: StateTimeoutRegistry,
    fallback_max_tracks: int,
) -> None:
    _LOG.info("Tracks plugin registered: /track /mytracks")
    deps = TracksDeps(
        settings=settings,
        tracks=tracks,
        spotify=spotify,
        timeouts=timeouts,
        fallback_max_tracks=fallback_max_tracks,
    )
    register_add_handlers(router, deps)
    register_my_tracks_handlers(router, deps)
