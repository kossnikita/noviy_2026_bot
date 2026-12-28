from __future__ import annotations

import hashlib
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocket

from api.app import create_app
from core.db import create_db
from core.models import ApiToken, Base


def _client():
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


def test_create_wins_triggers_broadcast():
    c, _app = _client()
    r = c.post("/slot/prize", json={"name": "p1", "title": "Prize 1"})
    assert r.status_code == 201

    with patch("api.slot._broadcast_slot_win_bg") as mock_broadcast:
        r = c.post(
            "/slot/win",
            json={
                "wins": [
                    {"user_id": 123, "prize_name": "p1"},
                    {"user_id": 123, "prize_name": "p1"},
                    {"user_id": 456, "prize_name": "p1"},
                ]
            },
        )
        assert r.status_code == 201
        assert mock_broadcast.call_count == 3
        calls = mock_broadcast.call_args_list
        assert [call[0][1]["user_id"] for call in calls] == [
            123,
            123,
            456,
        ]


@pytest.mark.asyncio
async def test_player_broadcast_slot_win_sends_to_clients():
    _c, app = _client()
    player = app.state.player
    mock_ws = AsyncMock(spec=WebSocket)
    player._hub.add_client(mock_ws)
    try:
        win_data = {
            "id": 1,
            "user_id": 123,
            "prize": {"name": "test_prize", "title": "Test Prize"},
            "won_at": "2025-12-31T12:00:00Z",
        }
        await player.broadcast_slot_win(win_data)
        queue = player._hub.queue
        assert queue is not None
        await queue.join()

        mock_ws.send_json.assert_awaited_once()
        payload = mock_ws.send_json.call_args[0][0]
        assert payload["type"] == "slot_win"
        assert payload["id"] == 1
        assert payload["user_id"] == 123
        assert payload["prize"]["title"] == "Test Prize"
        assert mock_ws in player._hub.clients
    finally:
        await player.stop()


@pytest.mark.asyncio
async def test_player_broadcast_removes_dead_clients_and_handles_empty():
    _c, app = _client()
    player = app.state.player
    ok_ws = AsyncMock(spec=WebSocket)
    dead_ws = AsyncMock(spec=WebSocket)
    dead_ws.send_json.side_effect = RuntimeError("Connection closed")
    player._hub.add_client(ok_ws)
    player._hub.add_client(dead_ws)
    try:
        await player.broadcast_slot_win(
            {"id": 2, "user_id": 456, "prize": {"name": "p", "title": "P"}}
        )
        queue = player._hub.queue
        assert queue is not None
        await queue.join()

        ok_ws.send_json.assert_awaited_once()
        assert ok_ws in player._hub.clients
        assert dead_ws not in player._hub.clients

        player._hub.clients.clear()
        await player.broadcast_slot_win(
            {"id": 3, "user_id": 789, "prize": {"name": "p", "title": "P"}}
        )
        await queue.join()
        assert player._hub.clients == set()
    finally:
        await player.stop()
