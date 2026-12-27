from __future__ import annotations

import hashlib
import json
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from api.app import create_app
from api.db_sa import ApiToken
from api.ws_td import TdWsManager
import api.ws_td as ws_td_module
from core.context import build_services
from core.models import Photo, TdEvent
from core.services.common import utcnow


def _setup(db):
    token = "TEST_TOKEN"
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with db.session() as s:
        s.add(ApiToken(token_hash=token_hash, label="test"))
        s.commit()
    services = build_services(db)
    app = create_app(db=db, services=services)
    return TestClient(app), app, services


def _insert_media(
    db,
    *,
    public_id="m_abc123",
    message_id=10,
    chat_id=-100,
):
    with db.session() as s:
        row = Photo(
            name=f"{public_id}.jpg",
            url=f"/media/{public_id}.jpg",
            added_by=1,
            public_id=public_id,
            media_type="photo",
            chat_id=chat_id,
            message_id=message_id,
        )
        s.add(row)
        s.commit()
        return row


def test_ws_td_rejects_invalid_and_missing_token(db):
    client, _app, _services = _setup(db)
    with client:
        for url in ("/ws/td?token=wrong", "/ws/td"):
            with pytest.raises(WebSocketDisconnect) as exc_info:
                with client.websocket_connect(url) as ws:
                    ws.receive_json()
            assert exc_info.value.code == 4401


def test_ws_td_bad_since_sends_error_and_closes_4400(db):
    client, _app, services = _setup(db)
    services.td.emit_command(
        "boom", {}, {"tg_id": 1, "name": "A", "username": None}
    )
    with client:
        for bad in ("abc", "-1", "999"):
            with client.websocket_connect(
                f"/ws/td?token=TEST_TOKEN&since={bad}"
            ) as ws:
                error = ws.receive_json()
                assert error["type"] == "error"
                assert error["v"] == 1
                assert error["data"]["code"] == "bad_since"
                assert "seq" not in error
                with pytest.raises(WebSocketDisconnect) as exc_info:
                    ws.receive_json()
                assert exc_info.value.code == 4400


def test_ws_td_hello_replay_ready_and_filters(db):
    client, _app, services = _setup(db)
    author = {"tg_id": 5, "name": "Саня", "username": "sanya"}
    old_cmd = services.td.emit_command(
        "boom",
        {},
        author,
        created_at=utcnow() - timedelta(seconds=60),
    )
    with db.session() as s:
        media_row = TdEvent(
            type="media.new",
            data_json=json.dumps({"id": "m_1", "kind": "photo"}),
            created_at=utcnow(),
        )
        s.add(media_row)
        s.commit()
    fresh_cmd = services.td.emit_command("snow", {}, author)
    control = services.td.toggle_blackout({"tg_id": 1, "name": "Макс"})
    assert old_cmd["seq"] == 1
    assert fresh_cmd["seq"] == 3
    assert control["seq"] == 4

    with client:
        with client.websocket_connect(
            "/ws/td?token=TEST_TOKEN&since=0"
        ) as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello"
            assert "seq" not in hello
            assert hello["data"]["seq_head"] == 4
            assert hello["data"]["replay_from"] == 0
            assert hello["data"]["state"] == {
                "blackout": True,
                "paused": False,
                "phase": "auto",
                "chat_media": True,
                "pads": True,
            }
            replay_one = ws.receive_json()
            assert replay_one["type"] == "media.new"
            assert replay_one["seq"] == 2
            assert replay_one["data"]["id"] == "m_1"
            replay_two = ws.receive_json()
            assert replay_two["type"] == "command"
            assert replay_two["seq"] == 3
            assert replay_two["data"]["name"] == "snow"
            ready = ws.receive_json()
            assert ready["type"] == "ready"
            assert "seq" not in ready
            assert ready["data"]["seq_head"] == 4

        with client.websocket_connect(
            "/ws/td?token=TEST_TOKEN&since=2"
        ) as ws:
            hello = ws.receive_json()
            assert hello["data"]["replay_from"] == 2
            event = ws.receive_json()
            assert event["seq"] == 3
            ready = ws.receive_json()
            assert ready["type"] == "ready"

        with client.websocket_connect(
            "/ws/td?token=TEST_TOKEN&since=4"
        ) as ws:
            hello = ws.receive_json()
            assert hello["data"]["seq_head"] == 4
            ready = ws.receive_json()
            assert ready["type"] == "ready"


def test_ws_td_live_events_for_multiple_clients(
    db, monkeypatch
):
    client, _app, services = _setup(db)
    author = {"tg_id": 5, "name": "Саня", "username": "sanya"}
    with client:
        with client.websocket_connect(
            "/ws/td?token=TEST_TOKEN"
        ) as ws1, client.websocket_connect(
            "/ws/td?token=TEST_TOKEN"
        ) as ws2:
            for ws in (ws1, ws2):
                assert ws.receive_json()["type"] == "hello"
                assert ws.receive_json()["type"] == "ready"

            services.td.emit_command("salute", {}, author)

            for ws in (ws1, ws2):
                message = ws.receive_json()
                assert message["type"] == "command"
                assert message["seq"] == 1
                assert message["data"]["name"] == "salute"


def test_ws_td_heartbeat(db, monkeypatch):
    monkeypatch.setattr(ws_td_module, "HEARTBEAT_INTERVAL_S", 0.05)
    client, _app, _services = _setup(db)
    with client:
        with client.websocket_connect(
            "/ws/td?token=TEST_TOKEN"
        ) as ws:
            assert ws.receive_json()["type"] == "hello"
            assert ws.receive_json()["type"] == "ready"
            heartbeat = ws.receive_json()
            assert heartbeat["type"] == "heartbeat"
            assert "seq" not in heartbeat
            assert heartbeat["data"] == {"seq_head": 0}


def test_ws_td_inbound_status_and_media_shown(db, monkeypatch):
    client, _app, services = _setup(db)
    photo = _insert_media(db, public_id="m_shown1", message_id=55)
    with client:
        with client.websocket_connect(
            "/ws/td?token=TEST_TOKEN"
        ) as ws:
            assert ws.receive_json()["type"] == "hello"
            assert ws.receive_json()["type"] == "ready"

            ws.send_json(
                {
                    "type": "status",
                    "data": {
                        "fps": 60,
                        "scene": "liquid_metal",
                        "phase": "peak",
                        "queue": 3,
                        "blackout": False,
                    },
                }
            )
            deadline = time.time() + 2.0
            while time.time() < deadline:
                snap = services.td.get_status()
                if snap.data is not None:
                    break
                time.sleep(0.02)
            assert snap.data["scene"] == "liquid_metal"
            assert snap.data["queue"] == 3

            ws.send_json(
                {"type": "media.shown", "data": {"id": photo.public_id}}
            )
            deadline = time.time() + 2.0
            job = None
            while time.time() < deadline:
                job = services.outbox.get_by_dedup("td:shown:m_shown1")
                if job is not None:
                    break
                time.sleep(0.02)
            assert job is not None
            assert job.kind == "td_media_shown"
            assert json.loads(job.payload_json) == {
                "media_id": "m_shown1",
                "chat_id": -100,
                "message_id": 55,
            }


def test_ws_td_invalid_client_messages_are_ignored(db):
    client, _app, _services = _setup(db)
    with client:
        with client.websocket_connect(
            "/ws/td?token=TEST_TOKEN"
        ) as ws:
            assert ws.receive_json()["type"] == "hello"
            assert ws.receive_json()["type"] == "ready"
            ws.send_text("not json")
            ws.send_json({"type": "unknown", "data": {}})
            ws.send_json({"type": "status", "data": []})
            # Connection remains usable: server still responds to a close.
            ws.close()


@pytest.mark.asyncio
async def test_td_ws_manager_close_all_uses_1012():
    class FakeWs:
        def __init__(self):
            self.codes = []

        async def close(self, code=1000):
            self.codes.append(code)

    manager = TdWsManager()
    first = FakeWs()
    second = FakeWs()
    manager.add(first)
    manager.add(second)
    await manager.close_all(code=1012)
    assert first.codes == [1012]
    assert second.codes == [1012]
    assert manager.count == 0


def test_lifespan_closes_td_ws_with_1012(db):
    client, app, _services = _setup(db)

    class FakeManager:
        def __init__(self):
            self.codes = []

        async def close_all(self, code=1012):
            self.codes.append(code)

    manager = FakeManager()
    app.state.td_ws_manager = manager
    with client:
        pass
    assert manager.codes == [1012]
