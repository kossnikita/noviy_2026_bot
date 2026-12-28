from __future__ import annotations

import asyncio
from typing import Optional

from core.services import SettingsService


async def is_tracks_closed(
    settings: SettingsService,
) -> tuple[bool, Optional[int]]:
    return await asyncio.to_thread(settings.is_tracks_closed)


async def is_tracks_paused(settings: SettingsService) -> bool:
    return await asyncio.to_thread(settings.is_tracks_paused)


async def max_tracks_per_user(
    settings: SettingsService, fallback: int
) -> int:
    return await asyncio.to_thread(
        settings.get_max_tracks_per_user, fallback
    )


async def max_track_duration_ms(settings: SettingsService) -> int:
    return await asyncio.to_thread(settings.get_max_track_duration_ms)


async def get_tracks_close_ts(
    settings: SettingsService,
) -> Optional[int]:
    return await asyncio.to_thread(settings.get_tracks_close_ts)
