from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from api.auth import check_pads_token, check_token_value
from api.pads_hub import PadsHub, get_pads_hub
from api.ws_td import TdWsManager
from core.context import Services
from core.services import build_td_message

logger = logging.getLogger("api.ws_pads")

router = APIRouter()

HEARTBEAT_INTERVAL_S = 10.0
STATUS_POLL_S = 0.5
MAX_MESSAGE_BYTES = 2048
MAX_STATE_VALUES = 64
RATE_LIMIT_PER_S = 100

_NAME_RE = re.compile(r"[a-z0-9_]{1,32}")


def get_pads_ws_manager(app) -> TdWsManager:
    manager = getattr(app.state, "pads_ws_manager", None)
    if manager is None:
        manager = TdWsManager()
        app.state.pads_ws_manager = manager
    return manager


class RateLimiter:
    """Token bucket: `rate` messages per second with a one second burst."""

    def __init__(self, rate: float) -> None:
        self._rate = float(rate)
        self._tokens = float(rate)
        self._last = time.monotonic()

    def allow(self) -> bool:
        now = time.monotonic()
        self._tokens = min(
            self._rate, self._tokens + (now - self._last) * self._rate
        )
        self._last = now
        if self._tokens < 1.0:
            return False
        self._tokens -= 1.0
        return True


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_value(value: Any) -> bool:
    # NaN and infinities fail the range check as well.
    return _is_number(value) and 0 <= value <= 1


def _is_name(value: Any) -> bool:
    return isinstance(value, str) and _NAME_RE.fullmatch(value) is not None


def parse_message(text: str) -> Optional[tuple[str, dict[str, Any]]]:
    """Validate a sender message and keep only the documented fields."""
    if len(text.encode("utf-8", "surrogatepass")) > MAX_MESSAGE_BYTES:
        return None
    try:
        payload = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    msg_type = payload.get("type")
    data = payload.get("data")
    if not isinstance(data, dict):
        return None

    if msg_type == "ping":
        sent_at = data.get("t")
        return ("ping", {"t": sent_at}) if _is_number(sent_at) else None

    n = data.get("n")
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        return None
    if msg_type == "fx":
        name, value = data.get("name"), data.get("value")
        if not _is_name(name) or not _is_value(value):
            return None
        return "fx", {"n": n, "name": name, "value": value}
    if msg_type == "fx.state":
        values = data.get("values")
        if not isinstance(values, dict) or len(values) > MAX_STATE_VALUES:
            return None
        if not all(_is_name(k) and _is_value(v) for k, v in values.items()):
            return None
        return "fx.state", {"n": n, "values": values}
    return None


def _is_button_edge(parsed: Optional[tuple[str, dict[str, Any]]]) -> bool:
    return (
        parsed is not None
        and parsed[0] == "fx"
        and parsed[1]["value"] in (0, 1)
    )


async def _receive_loop(ws: WebSocket, hub: PadsHub, sid: str) -> None:
    limiter = RateLimiter(RATE_LIMIT_PER_S)
    while True:
        message = await ws.receive()
        if message["type"] == "websocket.disconnect":
            return
        parsed = parse_message(message.get("text") or "")
        if not limiter.allow() and not _is_button_edge(parsed):
            continue
        if parsed is None:
            await ws.send_json(
                build_td_message(
                    "error",
                    {
                        "code": "bad_message",
                        "message": "message does not match the contract",
                    },
                )
            )
            continue
        msg_type, data = parsed
        if msg_type == "ping":
            await ws.send_json(build_td_message("pong", data))
        else:
            hub.relay(msg_type, sid, data)


async def _status_loop(
    ws: WebSocket,
    services: Services,
    hub: PadsHub,
    last: tuple[bool, bool],
) -> None:
    bus = services.td_bus
    version = bus.version
    while True:
        version = await bus.wait_for_change(version, timeout=STATUS_POLL_S)
        hub.set_enabled(await asyncio.to_thread(services.td.is_pads_enabled))
        current = (hub.td_online, hub.enabled)
        if current != last:
            last = current
            await ws.send_json(
                build_td_message(
                    "pads.status",
                    {"td_online": current[0], "pads": current[1]},
                )
            )


async def _heartbeat_loop(ws: WebSocket) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL_S)
        await ws.send_json(build_td_message("heartbeat", {}))


async def _auth_close_code(ws: WebSocket) -> Optional[int]:
    token = ws.query_params.get("token")
    if check_pads_token(token):
        return None
    db = getattr(ws.app.state, "db", None)
    ok, _err = await asyncio.to_thread(check_token_value, db, token)
    return 4403 if ok else 4401


@router.websocket("/ws/pads")
async def ws_pads(ws: WebSocket) -> None:
    close_code = await _auth_close_code(ws)
    await ws.accept()
    if close_code is not None:
        await ws.close(code=close_code)
        return

    services: Services = ws.app.state.services
    services.td_bus.bind_loop()
    hub = get_pads_hub(ws.app)
    manager = get_pads_ws_manager(ws.app)
    manager.add(ws)
    sid = hub.add_sender()
    tasks: list[asyncio.Task] = []
    try:
        hub.set_enabled(await asyncio.to_thread(services.td.is_pads_enabled))
        status = (hub.td_online, hub.enabled)
        await ws.send_json(
            build_td_message(
                "hello",
                {"sid": sid, "td_online": status[0], "pads": status[1]},
            )
        )
        tasks = [
            asyncio.create_task(
                _receive_loop(ws, hub, sid), name="ws-pads-receive"
            ),
            asyncio.create_task(
                _status_loop(ws, services, hub, status),
                name="ws-pads-status",
            ),
            asyncio.create_task(
                _heartbeat_loop(ws), name="ws-pads-heartbeat"
            ),
        ]
        done, _pending = await asyncio.wait(
            tasks, return_when=asyncio.FIRST_COMPLETED
        )
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, WebSocketDisconnect):
                logger.warning("WS /ws/pads task stopped: %s", exc)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("WS /ws/pads error")
    finally:
        hub.remove_sender(sid)
        manager.remove(ws)
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        logger.info("WS /ws/pads disconnected sid=%s", sid)
