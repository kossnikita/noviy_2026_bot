from __future__ import annotations

import asyncio
import secrets
from typing import Any

from core.services import build_td_message

TD_QUEUE_SIZE = 256


class PadsHub:
    """In-memory fan-out of DJ pad events to connected TouchDesigner clients.

    Nothing here touches the database: pad events are live-only, have no
    `seq` and are never replayed. See section 6 of `td-ws-contract.md`.
    """

    def __init__(self) -> None:
        self.enabled = True
        self._td_queues: set[asyncio.Queue[dict[str, Any]]] = set()
        self._senders: set[str] = set()

    @property
    def td_online(self) -> bool:
        return bool(self._td_queues)

    def add_td(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(TD_QUEUE_SIZE)
        self._td_queues.add(queue)
        return queue

    def remove_td(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._td_queues.discard(queue)

    def add_sender(self) -> str:
        sid = f"p_{secrets.token_hex(4)}"
        self._senders.add(sid)
        return sid

    def remove_sender(self, sid: str) -> None:
        if sid not in self._senders:
            return
        self._senders.discard(sid)
        if self.enabled:
            self._publish("fx.gone", {"sid": sid})

    def set_enabled(self, enabled: bool) -> None:
        if enabled == self.enabled:
            return
        self.enabled = enabled
        if not enabled:
            for sid in self._senders:
                self._publish("fx.gone", {"sid": sid})

    def relay(self, msg_type: str, sid: str, data: dict[str, Any]) -> None:
        if self.enabled:
            self._publish(msg_type, {"sid": sid, **data})

    def _publish(self, msg_type: str, data: dict[str, Any]) -> None:
        message = build_td_message(msg_type, data)
        for queue in self._td_queues:
            if queue.full():
                # A stalled client loses the oldest event; the next
                # `fx.state` snapshot brings it back in sync.
                queue.get_nowait()
            queue.put_nowait(message)


def get_pads_hub(app) -> PadsHub:
    hub = getattr(app.state, "pads_hub", None)
    if hub is None:
        hub = PadsHub()
        app.state.pads_hub = hub
    return hub
