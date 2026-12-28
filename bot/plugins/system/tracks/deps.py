from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from bot.integrations.spotify_client import SpotifyClient
from bot.plugins.system.tracks.access import (
    get_tracks_close_ts,
    is_tracks_closed,
    is_tracks_paused,
    max_track_duration_ms,
    max_tracks_per_user,
)
from bot.state_timeouts import StateTimeoutRegistry
from core.services import SettingsService, TracksService


@dataclass(frozen=True)
class TracksDeps:
    settings: SettingsService
    tracks: TracksService
    spotify: SpotifyClient
    timeouts: StateTimeoutRegistry
    fallback_max_tracks: int

    async def is_closed(self) -> tuple[bool, Optional[int]]:
        return await is_tracks_closed(self.settings)

    async def is_paused(self) -> bool:
        return await is_tracks_paused(self.settings)

    async def max_tracks(self) -> int:
        return await max_tracks_per_user(
            self.settings, self.fallback_max_tracks
        )

    async def max_duration_ms(self) -> int:
        return await max_track_duration_ms(self.settings)

    async def get_close_ts(self) -> Optional[int]:
        return await get_tracks_close_ts(self.settings)
