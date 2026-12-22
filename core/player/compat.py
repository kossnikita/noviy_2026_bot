"""Compatibility/debug accessors for PlayerService internals.

The service itself talks to its state, broadcast hub and Spotify coordinator
through dedicated objects; these properties preserve the historical attribute
names used by tests and operational tooling.
"""

from __future__ import annotations

import asyncio
from typing import Any


class PlayerServiceCompatMixin:
    _state_lock: Any
    _hub: Any
    _spotify_coordinator: Any
    _state: Any

    @property
    def lock(self) -> asyncio.Lock:
        return self._state_lock

    @property
    def clients(self) -> set[Any]:
        return self._hub.clients

    @property
    def SEND_TIMEOUT_S(self) -> float:
        return self._hub.send_timeout_s

    @SEND_TIMEOUT_S.setter
    def SEND_TIMEOUT_S(self, value: float) -> None:
        self._hub.send_timeout_s = float(value)

    @property
    def _queue(self):
        return self._hub.queue

    @property
    def _client_meta(self):
        return self._hub.client_meta

    @property
    def _token_getter(self):
        return self._spotify_coordinator.token_getter

    @_token_getter.setter
    def _token_getter(self, value) -> None:
        self._spotify_coordinator.token_getter = value

    @property
    def _spotify(self):
        return self._spotify_coordinator.module

    @_spotify.setter
    def _spotify(self, value) -> None:
        self._spotify_coordinator.module = value

    @property
    def _playing(self) -> bool:
        return self._state.playing

    @_playing.setter
    def _playing(self, value: bool) -> None:
        self._state.playing = value

    @property
    def _index(self):
        return self._state.index

    @_index.setter
    def _index(self, value) -> None:
        self._state.index = value

    @property
    def _playlist(self):
        return self._state.playlist

    @_playlist.setter
    def _playlist(self, value) -> None:
        self._state.playlist = value

    @property
    def _version(self) -> int:
        return self._state.version

    @_version.setter
    def _version(self, value: int) -> None:
        self._state.version = value

    @property
    def _spotify_playlist_id(self):
        return self._state.spotify_playlist_id

    @_spotify_playlist_id.setter
    def _spotify_playlist_id(self, value) -> None:
        self._state.spotify_playlist_id = value

    @property
    def _playlist_generation(self) -> int:
        return self._state.playlist_generation

    @_playlist_generation.setter
    def _playlist_generation(self, value: int) -> None:
        self._state.playlist_generation = value

    @property
    def _sync_dirty(self) -> bool:
        return self._state.sync_dirty

    @_sync_dirty.setter
    def _sync_dirty(self, value: bool) -> None:
        self._state.sync_dirty = value

    @property
    def _loop(self):
        return self._hub.loop

    @property
    def _broadcast_task(self):
        return self._hub.broadcast_task

    def _remove_client_nowait(self, ws: Any) -> None:
        self._hub.remove_client_nowait(ws)
