from __future__ import annotations

import hashlib

from fastapi.testclient import TestClient

from api.app import create_app
from core.models import ApiToken


def _client(db):
    token = "TEST_TOKEN"
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with db.session() as s:
        s.add(ApiToken(token_hash=token_hash, label="test"))
        s.commit()
    app = create_app(db=db)
    c = TestClient(app)
    c.headers.update({"Authorization": f"Bearer {token}"})
    return c, app


def test_slot_win_route_broadcasts_via_main_loop_queue(db):
    client, app = _client(db)
    app.state.services.prizes.create_prize("p1", "Prize 1")
    with client:
        with client.websocket_connect("/ws/player") as ws:
            initial = ws.receive_json()
            assert initial["type"] == "state"

            r = client.post(
                "/slot/win",
                json={"wins": [{"user_id": 123, "prize_name": "p1"}]},
            )
            assert r.status_code == 201
            win_id = r.json()[0]["id"]

            msg = ws.receive_json()
            assert msg["type"] == "slot_win"
            assert msg["id"] == win_id
            assert msg["user_id"] == 123
            assert msg["prize"]["name"] == "p1"
