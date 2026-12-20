from __future__ import annotations

import asyncio
import inspect
import logging
from typing import Any, Callable, Optional

from core import spotify_playlist
from core.spotify_store import get_valid_access_token

from .state import PlayerState

logger = logging.getLogger("player.spotify")


class SpotifyCoordinator:
    """Serialized Spotify commands and playlist synchronization."""

    def __init__(
        self,
        *,
        token_getter: Optional[Callable[[], Optional[str]]] = None,
        module: Any = None,
    ):
        self.token_getter = token_getter or get_valid_access_token
        self.module = module or spotify_playlist
        self._lock = asyncio.Lock()

    async def _get_token(self) -> Optional[str]:
        try:
            return await asyncio.to_thread(self.token_getter)
        except Exception as e:
            logger.warning("Failed to get Spotify token: %s", e)
            return None

    @staticmethod
    async def _call(fn: Callable[..., Any], *args, **kwargs) -> Any:
        if inspect.iscoroutinefunction(fn):
            return await fn(*args, **kwargs)
        result = await asyncio.to_thread(fn, *args, **kwargs)
        if inspect.isawaitable(result):
            return await result
        return result

    async def action(self, action: str, *args, **kwargs) -> bool:
        async with self._lock:
            token = await self._get_token()
            if not token:
                return False
            try:
                await self._call(
                    getattr(self.module, action), token, *args, **kwargs
                )
                return True
            except Exception as e:
                logger.warning("Spotify %s failed: %s", action, e)
                return False

    async def sync_playlist(
        self, state: PlayerState, state_lock: asyncio.Lock
    ) -> Optional[str]:
        async with self._lock:
            token = await self._get_token()
            if not token:
                logger.warning("Cannot sync Spotify playlist: no token available")
                return None
            last_id: Optional[str] = None
            while True:
                async with state_lock:
                    generation = state.playlist_generation
                    spotify_ids = state.spotify_track_ids()
                    existing_id = state.spotify_playlist_id
                try:
                    if existing_id:
                        playlist_id = existing_id
                    else:
                        playlist_id = await self._call(
                            self.module.get_or_create_playlist, token
                        )
                        async with state_lock:
                            if state.spotify_playlist_id is None:
                                state.spotify_playlist_id = playlist_id
                            else:
                                playlist_id = state.spotify_playlist_id
                    await self._call(
                        self.module.replace_playlist_tracks,
                        token,
                        playlist_id,
                        spotify_ids,
                    )
                    last_id = playlist_id
                    logger.info(
                        "Synced %d tracks to Spotify playlist %s",
                        len(spotify_ids),
                        playlist_id,
                    )
                except Exception as e:
                    logger.error("Failed to sync Spotify playlist: %s", e)
                    return None
                async with state_lock:
                    if state.playlist_generation == generation:
                        state.sync_dirty = False
                        break
            return last_id
