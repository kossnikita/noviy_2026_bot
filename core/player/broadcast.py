from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger("player.broadcast")


@dataclass
class _ClientMeta:
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_version: Optional[int] = None


class PlayerBroadcastHub:
    """WebSocket client registry and ordered state broadcast queue."""

    def __init__(self, *, send_timeout_s: float = 5.0):
        self.send_timeout_s = float(send_timeout_s)
        self.clients: set[Any] = set()
        self._client_meta: dict[Any, _ClientMeta] = {}
        self._clients_lock = asyncio.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._queue: Optional[asyncio.Queue[Optional[dict[str, Any]]]] = None
        self._broadcast_task: Optional[asyncio.Task[None]] = None

    @property
    def loop(self) -> Optional[asyncio.AbstractEventLoop]:
        return self._loop

    @property
    def queue(self) -> Optional[asyncio.Queue[Optional[dict[str, Any]]]]:
        return self._queue

    @property
    def client_meta(self) -> dict[Any, _ClientMeta]:
        return self._client_meta

    @property
    def broadcast_task(self) -> Optional[asyncio.Task[None]]:
        return self._broadcast_task

    def ensure_started(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._loop is loop and self._broadcast_task is not None:
            if not self._broadcast_task.done():
                return
        if self._loop is not None and self._loop is not loop:
            if not self._loop.is_closed() and self._loop.is_running():
                logger.warning(
                    "PlayerBroadcastHub started on a new event loop; resetting tasks"
                )
        self._loop = loop
        self._queue = asyncio.Queue()
        self._broadcast_task = loop.create_task(
            self._broadcast_worker(), name="player-broadcast"
        )

    async def stop(self) -> None:
        task = self._broadcast_task
        if task is not None and not task.done():
            task.cancel()
        if self._queue is not None:
            self._queue.put_nowait(None)
        if task is not None:
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self._broadcast_task = None
        async with self._clients_lock:
            self.clients.clear()
            self._client_meta.clear()
        self._loop = None
        self._queue = None

    def add_client(self, ws: Any) -> None:
        self.clients.add(ws)
        self._client_meta[ws] = _ClientMeta()

    async def disconnect(self, ws: Any) -> None:
        self.remove_client_nowait(ws)

    def remove_client_nowait(self, ws: Any) -> None:
        self.clients.discard(ws)
        self._client_meta.pop(ws, None)

    async def send(
        self, ws: Any, payload: dict[str, Any], *, ordered: bool = False
    ) -> bool:
        self.ensure_started()
        meta = self._client_meta.get(ws)
        if meta is None:
            meta = _ClientMeta()
            self._client_meta[ws] = meta
        async with meta.send_lock:
            version = (
                payload.get("version")
                if payload.get("type") == "state"
                else None
            )
            if (
                ordered
                and version is not None
                and meta.last_version is not None
                and int(version) <= meta.last_version
            ):
                return True
            try:
                await asyncio.wait_for(
                    ws.send_json(payload), timeout=self.send_timeout_s
                )
            except Exception:
                self.remove_client_nowait(ws)
                return False
            if version is not None:
                meta.last_version = max(
                    int(version), meta.last_version or int(version)
                )
            return True

    def enqueue(self, payload: dict[str, Any]) -> None:
        if self._queue is not None:
            self._queue.put_nowait(payload)

    async def broadcast_slot_win(self, win_data: dict[str, Any]) -> None:
        self.ensure_started()
        self.enqueue({"type": "slot_win", **win_data})

    async def _dispatch(self, payload: dict[str, Any]) -> None:
        clients = list(self.clients)
        if not clients:
            return
        ordered = payload.get("type") == "state" and "version" in payload
        tasks = [
            asyncio.create_task(
                self.send(ws, payload, ordered=ordered)
            )
            for ws in clients
        ]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _broadcast_worker(self) -> None:
        queue = self._queue
        if queue is None:
            return
        while True:
            payload = await queue.get()
            try:
                if payload is None:
                    break
                await self._dispatch(payload)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Player broadcast failed")
            finally:
                queue.task_done()
