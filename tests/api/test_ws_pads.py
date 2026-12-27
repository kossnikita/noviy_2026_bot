from __future__ import annotations

import asyncio
import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import api.ws_pads as ws_pads_module
from api.app import create_app
from api.db_sa import ApiToken
from api.pads_hub import TD_QUEUE_SIZE, PadsHub
from api.ws_pads import RateLimiter, parse_message
from core.context import build_services

TD_URL = "/ws/td?token=TEST_TOKEN"
PADS_URL = "/ws/pads?token=PADS_TEST_TOKEN"


@pytest.fixture
def app_client(db, monkeypatch):
    monkeypatch.setenv("PADS_TOKEN", "PADS_TEST_TOKEN")
    token_hash = hashlib.sha256(b"TEST_TOKEN").hexdigest()
    with db.session() as s:
        s.add(ApiToken(token_hash=token_hash, label="test"))
        s.commit()
    services = build_services(db)
    with TestClient(create_app(db=db, services=services)) as client:
        yield client, services


def _open_td(ws):
    hello = ws.receive_json()
    assert hello["type"] == "hello"
    assert ws.receive_json()["type"] == "ready"
    return hello


def _receive_until(ws, msg_type):
    for _ in range(20):
        message = ws.receive_json()
        if message["type"] == msg_type:
            return message
    raise AssertionError(f"{msg_type} was not received")


def _fx(n, value, name="mosh_pull"):
    return {
        "v": 1,
        "type": "fx",
        "data": {"n": n, "name": name, "value": value},
    }


def _close_code(client, url):
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(url) as ws:
            ws.receive_json()
    return exc_info.value.code


def test_tokens_are_not_interchangeable(app_client):
    client, _services = app_client
    assert _close_code(client, "/ws/pads") == 4401
    assert _close_code(client, "/ws/pads?token=wrong") == 4401
    assert _close_code(client, "/ws/pads?token=TEST_TOKEN") == 4403
    assert _close_code(client, "/ws/td?token=PADS_TEST_TOKEN") == 4403
    response = client.get(
        "/settings", headers={"Authorization": "Bearer PADS_TEST_TOKEN"}
    )
    assert response.status_code == 401


def test_pads_disabled_without_token(app_client, monkeypatch):
    client, _services = app_client
    monkeypatch.setenv("PADS_TOKEN", "")
    assert _close_code(client, PADS_URL) == 4401
    assert _close_code(client, "/ws/pads?token=") == 4401


def test_fast_presses_arrive_in_order_without_seq(app_client):
    client, services = app_client
    with (
        client.websocket_connect(TD_URL) as td,
        client.websocket_connect(PADS_URL) as pads,
    ):
        assert _open_td(td)["data"]["state"]["pads"] is True
        hello = pads.receive_json()
        assert hello["type"] == "hello"
        assert hello["data"]["pads"] is True
        for n in range(1, 41):
            pads.send_json(_fx(n, n % 2))
        received = [_receive_until(td, "fx") for _ in range(40)]
        assert [m["data"]["n"] for m in received] == list(range(1, 41))
        assert received[0]["data"] == {
            "sid": hello["data"]["sid"],
            "n": 1,
            "name": "mosh_pull",
            "value": 1,
        }
        assert all("seq" not in m and m["v"] == 1 for m in received)
    assert services.td.get_seq_head() == 0


def test_every_td_client_receives_events(app_client):
    client, _services = app_client
    with (
        client.websocket_connect(TD_URL) as first,
        client.websocket_connect(TD_URL) as second,
        client.websocket_connect(PADS_URL) as pads,
    ):
        _open_td(first)
        _open_td(second)
        pads.receive_json()
        pads.send_json(_fx(1, 1))
        assert _receive_until(first, "fx")["data"]["n"] == 1
        assert _receive_until(second, "fx")["data"]["n"] == 1


def test_state_snapshot_and_gone_on_disconnect(app_client):
    client, _services = app_client
    values = {"mosh_pull": 1, "knob1": 0.62}
    with client.websocket_connect(TD_URL) as td:
        _open_td(td)
        with client.websocket_connect(PADS_URL) as pads:
            sid = pads.receive_json()["data"]["sid"]
            pads.send_json(
                {
                    "v": 1,
                    "type": "fx.state",
                    "data": {"n": 1, "values": values},
                }
            )
            state = _receive_until(td, "fx.state")
            assert state["data"] == {"sid": sid, "n": 1, "values": values}
        assert _receive_until(td, "fx.gone")["data"] == {"sid": sid}


def test_admin_switch_stops_relay(app_client):
    client, services = app_client
    by = {"tg_id": 1, "name": "Admin"}
    with (
        client.websocket_connect(TD_URL) as td,
        client.websocket_connect(PADS_URL) as pads,
    ):
        _open_td(td)
        sid = pads.receive_json()["data"]["sid"]

        services.td.apply_control("pads", False, by)
        while _receive_until(pads, "pads.status")["data"]["pads"]:
            pass
        assert _receive_until(td, "fx.gone")["data"] == {"sid": sid}
        pads.send_json(_fx(1, 1))
        pads.send_json({"v": 1, "type": "ping", "data": {"t": 1}})
        _receive_until(pads, "pong")

        services.td.apply_control("pads", True, by)
        while not _receive_until(pads, "pads.status")["data"]["pads"]:
            pass
        pads.send_json(_fx(2, 1))
        assert _receive_until(td, "fx")["data"]["n"] == 2


def test_status_reports_td_connection(app_client):
    client, _services = app_client
    with client.websocket_connect(PADS_URL) as pads:
        assert pads.receive_json()["data"]["td_online"] is False
        with client.websocket_connect(TD_URL) as td:
            _open_td(td)
            status = _receive_until(pads, "pads.status")
            assert status["data"]["td_online"] is True
        status = _receive_until(pads, "pads.status")
        assert status["data"]["td_online"] is False


def test_ping_heartbeat_and_bad_message(app_client, monkeypatch):
    client, _services = app_client
    monkeypatch.setattr(ws_pads_module, "HEARTBEAT_INTERVAL_S", 0.05)
    with client.websocket_connect(PADS_URL) as pads:
        pads.receive_json()
        pads.send_json({"v": 1, "type": "ping", "data": {"t": 1798370000123}})
        pong = _receive_until(pads, "pong")
        assert pong["data"] == {"t": 1798370000123}
        assert _receive_until(pads, "heartbeat")["data"] == {}
        pads.send_text("not json")
        error = _receive_until(pads, "error")
        assert error["data"]["code"] == "bad_message"
        pads.send_bytes(b"\x00")
        assert _receive_until(pads, "error")["data"]["code"] == "bad_message"


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"type": "fx"},
        {"type": "unknown", "data": {"n": 1}},
        _fx(-1, 1),
        _fx(True, 1),
        _fx("1", 1),
        _fx(1, 1.5),
        _fx(1, -0.1),
        _fx(1, True),
        _fx(1, "1"),
        _fx(1, float("nan")),
        _fx(1, 1, name="Mosh"),
        _fx(1, 1, name="a" * 33),
        _fx(1, 1, name="mosh\n"),
        {"type": "fx.state", "data": {"n": 1, "values": []}},
        {"type": "fx.state", "data": {"n": 1, "values": {"knob1": 2}}},
        {"type": "ping", "data": {"t": "now"}},
    ],
)
def test_parse_message_rejects(payload):
    assert parse_message(json.dumps(payload)) is None


def test_parse_message_limits_size_and_drops_extra_fields():
    message = _fx(1, 1)
    message["data"]["extra"] = "x"
    assert parse_message(json.dumps(message)) == (
        "fx",
        {"n": 1, "name": "mosh_pull", "value": 1},
    )
    message["data"]["extra"] = "x" * 2048
    assert parse_message(json.dumps(message)) is None
    assert parse_message("[" * 2000) is None


def test_rate_limiter_allows_burst_then_blocks(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(ws_pads_module.time, "monotonic", lambda: now[0])
    limiter = RateLimiter(100)
    assert sum(limiter.allow() for _ in range(150)) == 100
    now[0] += 0.5
    assert sum(limiter.allow() for _ in range(150)) == 50


def test_rate_limit_keeps_button_edges(app_client, monkeypatch):
    client, _services = app_client
    monkeypatch.setattr(ws_pads_module, "RATE_LIMIT_PER_S", 0)
    with (
        client.websocket_connect(TD_URL) as td,
        client.websocket_connect(PADS_URL) as pads,
    ):
        _open_td(td)
        pads.receive_json()
        pads.send_json(_fx(1, 0.5, name="knob1"))
        pads.send_json(_fx(2, 1))
        pads.send_json(_fx(3, 0))
        assert _receive_until(td, "fx")["data"]["n"] == 2
        assert _receive_until(td, "fx")["data"]["n"] == 3


@pytest.mark.asyncio
async def test_stalled_td_queue_drops_oldest_events():
    hub = PadsHub()
    queue: asyncio.Queue = hub.add_td()
    sid = hub.add_sender()
    for n in range(TD_QUEUE_SIZE + 5):
        hub.relay("fx", sid, {"n": n, "name": "burst", "value": 1})
    assert queue.qsize() == TD_QUEUE_SIZE
    assert queue.get_nowait()["data"]["n"] == 5
