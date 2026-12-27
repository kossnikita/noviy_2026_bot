from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from api.auth import check_pads_token, check_token_value
from api.pads_hub import get_pads_hub
from core.services import TdService, build_td_message
from core.services.td import TdEventBus

logger = logging.getLogger("api.ws_td")

router = APIRouter()

HEARTBEAT_INTERVAL_S = 10.0
LIVE_POLL_FALLBACK_S = 0.5


class TdWsManager:
    def __init__(self) -> None:
        self._sockets: set[WebSocket] = set()

    def add(self, ws: WebSocket) -> None:
        self._sockets.add(ws)

    def remove(self, ws: WebSocket) -> None:
        self._sockets.discard(ws)

    @property
    def count(self) -> int:
        return len(self._sockets)

    async def close_all(self, code: int = 1012) -> None:
        sockets = list(self._sockets)
        for ws in sockets:
            try:
                await ws.close(code=code)
            except Exception:
                pass
        self._sockets.clear()


def _get_manager(app) -> TdWsManager:
    manager = getattr(app.state, "td_ws_manager", None)
    if manager is None:
        manager = TdWsManager()
        app.state.td_ws_manager = manager
    return manager


def _parse_since(raw: Optional[str]) -> tuple[Optional[int], Optional[str]]:
    if raw is None:
        return 0, None
    value = str(raw).strip()
    if not value or value == "0":
        return 0, None
    try:
        parsed = int(value)
    except ValueError:
        return None, "since must be a non-negative integer"
    if parsed < 0:
        return None, "since must be a non-negative integer"
    return parsed, None


async def _send_error(
    ws: WebSocket, code: str, message: str
) -> None:
    try:
        await ws.send_json(
            build_td_message(
                "error", {"code": code, "message": message}
            )
        )
    except Exception:
        pass


async def _tail_events(
    ws: WebSocket,
    td: TdService,
    bus: TdEventBus,
    last_seq: int,
) -> None:
    seen_version = bus.version
    while True:
        events = await asyncio.to_thread(td.list_events_after, last_seq)
        for message in events:
            await ws.send_json(message)
            seq = message.get("seq")
            if isinstance(seq, int) and seq > last_seq:
                last_seq = seq
        seen_version = await bus.wait_for_change(
            seen_version, timeout=LIVE_POLL_FALLBACK_S
        )


async def _heartbeat_loop(ws: WebSocket, td: TdService) -> None:
    while True:
        await asyncio.sleep(float(HEARTBEAT_INTERVAL_S))
        seq_head = await asyncio.to_thread(td.get_seq_head)
        await ws.send_json(
            build_td_message("heartbeat", {"seq_head": seq_head})
        )


async def _pads_loop(
    ws: WebSocket, queue: asyncio.Queue[dict[str, Any]]
) -> None:
    while True:
        await ws.send_json(await queue.get())


async def _handle_client_message(
    ws: WebSocket, td: TdService, payload: Any
) -> None:
    if not isinstance(payload, dict):
        return
    msg_type = payload.get("type")
    data = payload.get("data")
    if not isinstance(data, dict):
        data = {}
    if msg_type == "status":
        await asyncio.to_thread(td.update_status, data)
    elif msg_type == "media.shown":
        media_id = data.get("id")
        if isinstance(media_id, str) and media_id.strip():
            await asyncio.to_thread(
                td.record_media_shown, media_id.strip()
            )


async def _receive_loop(ws: WebSocket, td: TdService) -> None:
    while True:
        text = await ws.receive_text()
        if not text:
            continue
        try:
            payload = json.loads(text)
        except Exception:
            continue
        try:
            await _handle_client_message(ws, td, payload)
        except Exception:
            logger.exception("WS /ws/td failed to handle client message")


@router.websocket("/ws/td")
async def ws_td(ws: WebSocket) -> None:
    db = getattr(ws.app.state, "db", None)
    token = ws.query_params.get("token")
    ok, _err = check_token_value(db, token)
    if not ok:
        await ws.accept()
        await ws.close(code=4403 if check_pads_token(token) else 4401)
        return

    await ws.accept()
    since, since_error = _parse_since(ws.query_params.get("since"))
    if since_error is not None or since is None:
        await _send_error(ws, "bad_since", since_error or "invalid since")
        await ws.close(code=4400)
        return

    services = ws.app.state.services
    td: TdService = services.td
    services.td_bus.bind_loop()
    manager = _get_manager(ws.app)
    manager.add(ws)
    pads_hub = get_pads_hub(ws.app)
    pads_queue: Optional[asyncio.Queue[dict[str, Any]]] = None
    tasks: list[asyncio.Task] = []
    try:
        seq_head = await asyncio.to_thread(td.get_seq_head)
        if since > seq_head:
            await _send_error(ws, "bad_since", "since > seq_head")
            await ws.close(code=4400)
            return

        state = await asyncio.to_thread(td.get_state)
        await ws.send_json(
            build_td_message(
                "hello",
                {
                    "seq_head": seq_head,
                    "replay_from": since,
                    "state": state,
                },
            )
        )
        replay = await asyncio.to_thread(td.replay_events, since)
        for message in replay:
            await ws.send_json(message)
        await ws.send_json(
            build_td_message("ready", {"seq_head": seq_head})
        )

        pads_queue = pads_hub.add_td()
        tasks = [
            asyncio.create_task(
                _pads_loop(ws, pads_queue), name="ws-td-pads"
            ),
            asyncio.create_task(
                _tail_events(ws, td, services.td_bus, seq_head),
                name="ws-td-tail",
            ),
            asyncio.create_task(
                _heartbeat_loop(ws, td), name="ws-td-heartbeat"
            ),
            asyncio.create_task(
                _receive_loop(ws, td), name="ws-td-receive"
            ),
        ]
        done, pending = await asyncio.wait(
            tasks, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        for task in pending:
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        for task in done:
            try:
                exc = task.exception()
                if exc is not None and not isinstance(
                    exc, WebSocketDisconnect
                ):
                    logger.warning(
                        "WS /ws/td task stopped: %s", exc
                    )
            except (asyncio.CancelledError, Exception):
                pass
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("WS /ws/td error")
    finally:
        if pads_queue is not None:
            pads_hub.remove_td(pads_queue)
        for task in tasks:
            if not task.done():
                task.cancel()
        for task in tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        manager.remove(ws)
        logger.info(
            "WS /ws/td disconnected client=%s",
            getattr(ws, "client", None),
        )
