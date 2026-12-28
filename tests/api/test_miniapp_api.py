from __future__ import annotations

import hashlib
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from core.models import ApiToken
from api.miniapp_auth import build_init_data_for_tests
from core.context import build_services
from core.models import SpotifyTrack
from core.services import TrackSettingsPatch

BOT_TOKEN = "123456:TEST-BOT-TOKEN"
API_TOKEN = "OLD_API_TOKEN"


def _init_headers(user_id: int, *, token: str = BOT_TOKEN, auth_date: int | None = None, username: str = "admin", first_name: str = "Admin", last_name: str | None = "User") -> dict[str, str]:
    now = int(time.time()) if auth_date is None else int(auth_date)
    user = {
        "id": user_id,
        "first_name": first_name,
        "username": username,
    }
    if last_name is not None:
        user["last_name"] = last_name
    init_data = build_init_data_for_tests(
        bot_token=token,
        user=user,
        auth_date=now,
        query_id="test-query",
    )
    return {"X-Telegram-Init-Data": init_data}


@pytest.fixture()
def miniapp(db, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", BOT_TOKEN)
    monkeypatch.setenv("EVENT_TIMEZONE", "Asia/Almaty")
    monkeypatch.setenv("ADMIN_ID", "999")
    services = build_services(db)
    app = create_app(services=services)
    token_hash = hashlib.sha256(API_TOKEN.encode("utf-8")).hexdigest()
    with db.session() as s:
        s.add(ApiToken(token_hash=token_hash, label="test"))
        s.commit()
    return TestClient(app), services


def _seed_admin(services, user_id: int = 10, **kwargs):
    services.users.create_user(
        user_id=user_id,
        username=kwargs.get("username", "admin"),
        first_name=kwargs.get("first_name", "Admin"),
        last_name=kwargs.get("last_name", "User"),
        is_admin=kwargs.get("is_admin", True),
        is_blacklisted=False,
    )


def test_miniapp_auth_validation_and_admin_checks(miniapp):
    client, services = miniapp
    _seed_admin(services, 10)
    _seed_admin(services, 11, is_admin=False)
    _seed_admin(services, 999, is_admin=False)

    r = client.get("/miniapp/me")
    assert r.status_code == 401

    r = client.get("/miniapp/me", headers=_init_headers(10, token="other"))
    assert r.status_code == 401

    valid_headers = _init_headers(10)
    tampered = valid_headers["X-Telegram-Init-Data"].replace(
        "Admin", "Hacker"
    )
    r = client.get(
        "/miniapp/me", headers={"X-Telegram-Init-Data": tampered}
    )
    assert r.status_code == 401

    now = int(time.time())
    r = client.get(
        "/miniapp/me",
        headers=_init_headers(10, auth_date=now - 25 * 3600),
    )
    assert r.status_code == 401

    r = client.get(
        "/miniapp/me",
        headers=_init_headers(10, auth_date=now + 3600),
    )
    assert r.status_code == 401

    r = client.get("/miniapp/me", headers=_init_headers(11))
    assert r.status_code == 403

    r = client.get("/miniapp/me", headers=_init_headers(12))
    assert r.status_code == 403

    r = client.get("/miniapp/me", headers=_init_headers(999))
    assert r.status_code == 403

    r = client.get("/miniapp/me", headers=_init_headers(10))
    assert r.status_code == 200
    body = r.json()
    assert body == {
        "id": 10,
        "username": "admin",
        "first_name": "Admin",
        "last_name": "User",
        "is_admin": True,
    }

    services.users.update_user(10, is_admin=False)
    r = client.get("/miniapp/me", headers=_init_headers(10))
    assert r.status_code == 403

    # Existing API token auth still works and is isolated from Mini App auth.
    r = client.get(
        "/users", headers={"Authorization": f"Bearer {API_TOKEN}"}
    )
    assert r.status_code == 200
    r = client.get("/users", headers=_init_headers(10))
    assert r.status_code == 401
    r = client.get(
        "/miniapp/me",
        headers={"Authorization": f"Bearer {API_TOKEN}"},
    )
    assert r.status_code == 401


def test_miniapp_requires_configured_bot_token(db, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "")
    services = build_services(db)
    client = TestClient(create_app(services=services))
    r = client.get(
        "/miniapp/me",
        headers={
            "X-Telegram-Init-Data": "auth_date=1&user=%7B%22id%22%3A1%7D&hash=x"
        },
    )
    assert r.status_code == 503


def test_miniapp_tracks_list_and_settings(miniapp):
    client, services = miniapp
    _seed_admin(services, 1, username="admin", first_name="Admin")
    services.users.create_user(
        user_id=2,
        username="alice",
        first_name="Alice",
        last_name="Smith",
        is_admin=False,
        is_blacklisted=False,
    )
    services.users.create_user(
        user_id=3,
        username=None,
        first_name="Bob",
        last_name=None,
        is_admin=False,
        is_blacklisted=False,
    )
    for index, added_by in enumerate((2, 3, 999, 2), start=1):
        services.tracks.create_track(
            spotify_id=f"sp-{index}",
            name=f"Song {index}",
            artist=f"Artist {index}",
            url=f"https://open.spotify.com/track/sp-{index}",
            added_by=added_by,
        )
    with services.db.session() as s:
        rows = {row.spotify_id: row for row in s.query(SpotifyTrack)}
        rows["sp-1"].added_at = datetime(2026, 1, 1, 10, 0, 0)
        rows["sp-2"].added_at = datetime(2026, 1, 2, 10, 0, 0)
        rows["sp-3"].added_at = datetime(2026, 1, 3, 10, 0, 0)
        rows["sp-4"].added_at = datetime(2026, 1, 4, 10, 0, 0)
        s.commit()

    headers = _init_headers(1)
    r = client.get("/miniapp/tracks?limit=2&offset=1", headers=headers)
    assert r.status_code == 200
    payload = r.json()
    assert payload["total"] == 4
    assert [item["spotify_id"] for item in payload["items"]] == [
        "sp-3",
        "sp-2",
    ]
    assert payload["items"][0]["author_label"] == "ID 999"
    assert payload["items"][1]["author_label"] == "Bob"
    assert payload["items"][1]["added_by"] == 3
    assert payload["items"][1]["added_at"].startswith("2026-01-02")

    r = client.get("/miniapp/tracks?limit=0", headers=headers)
    assert r.status_code == 422
    r = client.get("/miniapp/tracks?limit=201", headers=headers)
    assert r.status_code == 422
    r = client.get("/miniapp/tracks?offset=-1", headers=headers)
    assert r.status_code == 422

    r = client.get("/miniapp/tracks/settings", headers=headers)
    assert r.status_code == 200
    settings_payload = r.json()
    assert settings_payload["event_timezone"] == "Asia/Almaty"
    assert settings_payload["max_tracks_per_user"] == 0
    assert settings_payload["tracks_closed"] is False

    close_ts = int(time.time()) + 3600
    services.settings.apply_track_settings(
        TrackSettingsPatch(
            max_tracks_per_user=4,
            max_track_duration_ms=200000,
            tracks_close_at_ts=close_ts,
        )
    )
    r = client.get("/miniapp/tracks/settings", headers=headers)
    assert r.status_code == 200
    data = r.json()
    assert data["max_tracks_per_user"] == 4
    assert data["max_track_duration_ms"] == 200000
    assert data["tracks_close_at_ts"] == close_ts
    assert data["tracks_closed"] is False

    r = client.patch(
        "/miniapp/tracks/settings",
        headers=headers,
        json={"max_tracks_per_user": 2},
    )
    assert r.status_code == 200
    assert r.json()["max_tracks_per_user"] == 2
    assert r.json()["max_track_duration_ms"] == 200000
    assert services.settings.get_track_settings().max_tracks_per_user == 2

    r = client.patch(
        "/miniapp/tracks/settings",
        headers=headers,
        json={"max_track_duration_ms": 180000},
    )
    assert r.status_code == 200
    assert r.json()["max_track_duration_ms"] == 180000
    assert r.json()["max_tracks_per_user"] == 2

    r = client.patch(
        "/miniapp/tracks/settings",
        headers=headers,
        json={"tracks_close_at_ts": None},
    )
    assert r.status_code == 200
    assert r.json()["tracks_close_at_ts"] is None

    for bad_payload in (
        {"max_tracks_per_user": -1},
        {"max_tracks_per_user": None},
        {"max_track_duration_ms": 0},
        {"max_track_duration_ms": None},
        {"tracks_close_at_ts": 0},
        {},
        {"unknown": 1},
    ):
        r = client.patch(
            "/miniapp/tracks/settings",
            headers=headers,
            json=bad_payload,
        )
        assert r.status_code == 422, bad_payload

    services.settings.apply_track_settings(
        TrackSettingsPatch(tracks_close_at_ts=1)
    )
    r = client.get("/miniapp/tracks/settings", headers=headers)
    assert r.status_code == 200
    assert r.json()["tracks_closed"] is True
