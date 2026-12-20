from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from core.db import Db
from core.services import TracksService

from .broadcast import PlayerBroadcastHub
from .compat import PlayerServiceCompatMixin
from .spotify import SpotifyCoordinator
from .state import PlayerState

logger = logging.getLogger("player")


class PlayerService(PlayerServiceCompatMixin):
    """Shared player controller used by FastAPI, WebSocket and the bot.

    State changes are protected by a short ``asyncio.Lock``. Network operations
    (Spotify) and WebSocket sends happen outside that lock. State snapshots are
    broadcast through a single ordered queue with monotonic versions.
    """

    def __init__(
        self,
        db: Db,
        tracks: Optional[TracksService] = None,
        *,
        token_getter=None,
        spotify_module=None,
    ):
        self._tracks = tracks if tracks is not None else TracksService(db)
        self._state = PlayerState()
        self._state_lock = asyncio.Lock()
        self._hub = PlayerBroadcastHub()
        self._spotify_coordinator = SpotifyCoordinator(
            token_getter=token_getter, module=spotify_module
        )
        self._reconcile_pending: bool = False
        self._reconcile_task: Optional[asyncio.Task[None]] = None
        self._background_sync_task: Optional[asyncio.Task[Any]] = None

    # ------------------------------------------------------------------
    # Lifecycle / dependencies
    # ------------------------------------------------------------------

    def attach_tracks(self, tracks: TracksService) -> None:
        self._tracks = tracks

    def _ensure_started(self) -> None:
        self._hub.ensure_started()

    async def start(self) -> None:
        self._ensure_started()
        playlist = await self._load_playlist_from_db()
        async with self._state_lock:
            self._state.reconcile(playlist)

    async def stop(self) -> None:
        tasks: list[asyncio.Task[Any]] = []
        for attr in ("_reconcile_task", "_background_sync_task"):
            task = getattr(self, attr)
            if task is not None and not task.done():
                task.cancel()
                tasks.append(task)
        for task in tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self._reconcile_task = None
        self._background_sync_task = None
        await self._hub.stop()

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------

    def _bump_and_enqueue_locked(self) -> dict[str, Any]:
        payload = self._state.bump_version()
        self._hub.enqueue(payload)
        return payload

    async def _load_playlist_from_db(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._tracks.list_all_for_player)

    # ------------------------------------------------------------------
    # Clients / broadcast
    # ------------------------------------------------------------------

    async def connect_client(self, ws: Any) -> dict[str, Any]:
        self._ensure_started()
        playlist = await self._load_playlist_from_db()
        async with self._state_lock:
            self._state.reconcile(playlist)
            self._hub.add_client(ws)
            self._state.version += 1
            payload = self._state.snapshot()
        await self._hub.send(ws, payload, ordered=True)
        return payload

    async def disconnect_client(self, ws: Any) -> None:
        await self._hub.disconnect(ws)

    async def send(
        self, ws: Any, payload: dict[str, Any], *, ordered: bool = False
    ) -> bool:
        return await self._hub.send(ws, payload, ordered=ordered)

    async def broadcast_slot_win(self, win_data: dict[str, Any]) -> None:
        await self._hub.broadcast_slot_win(win_data)

    # ------------------------------------------------------------------
    # Public state operations
    # ------------------------------------------------------------------

    async def get_state_payload(self) -> dict[str, Any]:
        self._ensure_started()
        async with self._state_lock:
            return self._state.snapshot()

    async def get_playlist_payload(self) -> dict[str, Any]:
        self._ensure_started()
        async with self._state_lock:
            return self._state.playlist_snapshot()

    async def reload_and_broadcast(self) -> dict[str, Any]:
        self._ensure_started()
        playlist = await self._load_playlist_from_db()
        async with self._state_lock:
            self._state.reconcile(playlist)
            payload = self._bump_and_enqueue_locked()
        return payload

    def notify_tracks_changed(self) -> None:
        """Thread-safe notification that the DB tracks list changed."""
        loop = self._hub.loop
        if loop is None or loop.is_closed() or not loop.is_running():
            self._reconcile_pending = True
            return
        try:
            loop.call_soon_threadsafe(self._schedule_reconcile)
        except Exception:
            logger.exception("Failed to schedule player reconciliation")

    def _schedule_reconcile(self) -> None:
        self._reconcile_pending = True
        if self._reconcile_task is None or self._reconcile_task.done():
            self._reconcile_task = asyncio.create_task(
                self._reconcile_loop(), name="player-reconcile"
            )

    async def _reconcile_loop(self) -> None:
        while self._reconcile_pending:
            self._reconcile_pending = False
            try:
                playlist = await self._load_playlist_from_db()
                async with self._state_lock:
                    changed = self._state.reconcile(playlist)
                    if changed:
                        self._bump_and_enqueue_locked()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Player playlist reconciliation failed")

    async def ws_command(
        self, op: str, msg: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        """Apply a client WS command. Returns error payload or None."""
        self._ensure_started()
        async with self._state_lock:
            error = self._state.apply_ws_op(op, msg)
            if error is not None:
                return error
            self._bump_and_enqueue_locked()
        return None

    # ------------------------------------------------------------------
    # Spotify integration
    # ------------------------------------------------------------------

    async def _sync_spotify_playlist(self) -> Optional[str]:
        return await self._spotify_coordinator.sync_playlist(
            self._state, self._state_lock
        )

    async def _background_sync(self) -> None:
        try:
            await self._sync_spotify_playlist()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Background Spotify sync failed")

    def _schedule_background_sync(self) -> None:
        self._ensure_started()
        if (
            self._background_sync_task is None
            or self._background_sync_task.done()
        ):
            self._background_sync_task = asyncio.create_task(
                self._background_sync(), name="player-spotify-sync"
            )

    # -- HTTP / bot commands --

    async def play(self) -> dict[str, Any]:
        self._ensure_started()
        async with self._state_lock:
            self._state.start_playing()
            payload = self._bump_and_enqueue_locked()
            playlist_id = self._state.spotify_playlist_id
            index = self._state.index
        if playlist_id and index is not None:
            await self._spotify_coordinator.action(
                "start_playlist_playback",
                playlist_id,
                offset_index=index,
            )
        return payload

    async def pause(self) -> dict[str, Any]:
        self._ensure_started()
        async with self._state_lock:
            self._state.stop_playing()
            payload = self._bump_and_enqueue_locked()
        await self._spotify_coordinator.action("pause_playback")
        return payload

    async def next(self) -> dict[str, Any]:
        self._ensure_started()
        async with self._state_lock:
            self._state.advance(1)
            payload = self._bump_and_enqueue_locked()
        await self._spotify_coordinator.action("next_track")
        return payload

    async def prev(self) -> dict[str, Any]:
        self._ensure_started()
        async with self._state_lock:
            self._state.advance(-1)
            payload = self._bump_and_enqueue_locked()
        await self._spotify_coordinator.action("previous_track")
        return payload

    async def create_playlist(self) -> dict[str, Any]:
        self._ensure_started()
        playlist = await self._load_playlist_from_db()
        async with self._state_lock:
            self._state.reconcile(playlist)
            self._state.shuffle()
            payload = self._bump_and_enqueue_locked()
        self._schedule_background_sync()
        return payload

    async def sync(self) -> dict[str, Any]:
        self._ensure_started()
        playlist = await self._load_playlist_from_db()
        async with self._state_lock:
            self._state.reconcile(playlist)
            snapshot = self._bump_and_enqueue_locked()
        playlist_id = await self._sync_spotify_playlist()
        return {
            **snapshot,
            "spotify_playlist_id": playlist_id,
            "synced": playlist_id is not None,
        }

    async def execute_command(self, cmd: str) -> dict[str, Any]:
        name = (cmd or "").strip().lower()
        if name == "play":
            return await self.play()
        if name == "pause":
            return await self.pause()
        if name == "next":
            return await self.next()
        if name in {"prev", "previous"}:
            return await self.prev()
        if name in {"playlist", "create_playlist"}:
            return await self.create_playlist()
        if name == "sync":
            return await self.sync()
        raise ValueError(f"Unknown player command: {cmd}")


def player_state_payload(player: PlayerService) -> dict[str, Any]:
    """Synchronous snapshot helper for tests/debugging."""
    return player._state.snapshot()
