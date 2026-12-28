"""Integration tests for slot wins WebSocket broadcast end-to-end."""

from __future__ import annotations

import hashlib

from fastapi.testclient import TestClient

from api.app import create_app
from core.db import create_db
from core.models import ApiToken, Base


def _create_app_and_client():
    db = create_db(
        database_url="sqlite+pysqlite:///:memory:", db_path=":memory:"
    )
    Base.metadata.create_all(db.engine)

    token = "TEST_TOKEN"
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with db.session() as s:
        s.add(ApiToken(token_hash=token_hash, label="test"))
        s.commit()

    app = create_app(db=db)
    c = TestClient(app)
    c.headers.update({"Authorization": f"Bearer {token}"})
    return c, app


def test_websocket_receives_slot_win_broadcast():
    c, _app = _create_app_and_client()
    with c:
        r = c.post(
            "/slot/prize",
            json={"name": "test_prize", "title": "Test Prize"},
        )
        assert r.status_code == 201
        with c.websocket_connect("/ws/player") as ws:
            initial = ws.receive_json()
            assert initial["type"] == "state"

            r = c.post(
                "/slot/win",
                json={
                    "wins": [{"user_id": 123, "prize_name": "test_prize"}]
                },
            )
            assert r.status_code == 201
            msg = ws.receive_json()
            assert msg["type"] == "slot_win"
            assert msg["user_id"] == 123
            assert msg["prize"]["name"] == "test_prize"
            assert msg["prize"]["title"] == "Test Prize"


def test_multiple_websockets_receive_broadcast():
    c, _app = _create_app_and_client()
    with c:
        r = c.post("/slot/prize", json={"name": "p1", "title": "Prize 1"})
        assert r.status_code == 201
        with (
            c.websocket_connect("/ws/player") as ws1,
            c.websocket_connect("/ws/player") as ws2,
        ):
            ws1.receive_json()
            ws2.receive_json()

            r = c.post(
                "/slot/win",
                json={"wins": [{"user_id": 456, "prize_name": "p1"}]},
            )
            assert r.status_code == 201
            msg1 = ws1.receive_json()
            msg2 = ws2.receive_json()
            assert msg1["type"] == "slot_win"
            assert msg2["type"] == "slot_win"
            assert msg1["user_id"] == 456
            assert msg2["user_id"] == 456


def test_multiple_wins_broadcast_separately():
    c, _app = _create_app_and_client()
    with c:
        r = c.post("/slot/prize", json={"name": "p", "title": "Prize"})
        assert r.status_code == 201
        with c.websocket_connect("/ws/player") as ws:
            ws.receive_json()
            r = c.post(
                "/slot/win",
                json={
                    "wins": [
                        {"user_id": 111, "prize_name": "p"},
                        {"user_id": 222, "prize_name": "p"},
                        {"user_id": 333, "prize_name": "p"},
                    ]
                },
            )
            assert r.status_code == 201
            messages = [ws.receive_json() for _ in range(3)]
            assert {msg["type"] for msg in messages} == {"slot_win"}
            assert {msg["user_id"] for msg in messages} == {111, 222, 333}
