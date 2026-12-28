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
from core.services.guest_payments import parse_statement_text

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
    monkeypatch.setenv("GUEST_FEE_AMOUNT", "")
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


def _seed_user(
    services,
    user_id: int,
    *,
    username: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
    is_admin: bool = False,
):
    services.users.create_user(
        user_id=user_id,
        username=username,
        first_name=first_name,
        last_name=last_name,
        is_admin=is_admin,
        is_blacklisted=False,
    )


def test_miniapp_overview_access_toggles_and_blocked_admin(miniapp):
    client, services = miniapp
    _seed_admin(services, 1)
    _seed_user(services, 2, username="alice", first_name="Alice")
    headers = _init_headers(1)

    r = client.get("/miniapp/overview", headers=headers)
    assert r.status_code == 200
    payload = r.json()
    assert payload["access"] == {
        "allow_new_users": True,
        "guest_features_enabled": True,
    }
    assert payload["users"] == {"total": 2, "admins": 1, "banned": 0}
    assert payload["tracks"]["total"] == 0
    assert payload["tracks"]["accepting_enabled"] is True
    assert payload["tracks"]["accepting"] is True
    assert payload["tracks"]["closed"] is False
    assert payload["finance"]["available"] is False

    r = client.put(
        "/miniapp/access/new-users",
        headers=headers,
        json={"enabled": False},
    )
    assert r.status_code == 200
    assert r.json()["allow_new_users"] is False
    assert r.json()["guest_features_enabled"] is True
    assert services.settings.is_new_users_allowed() is False

    r = client.put(
        "/miniapp/access/new-users",
        headers=headers,
        json={"enabled": False},
    )
    assert r.status_code == 200
    assert r.json()["allow_new_users"] is False

    r = client.put(
        "/miniapp/access/guest-features",
        headers=headers,
        json={"enabled": False},
    )
    assert r.status_code == 200
    assert r.json()["guest_features_enabled"] is False
    assert services.settings.is_guest_features_enabled() is False

    services.users.update_user_fields(1, is_blacklisted=True, actor_id=2)
    r = client.get("/miniapp/me", headers=headers)
    assert r.status_code == 403


def test_miniapp_users_search_create_patch_and_self_protection(miniapp):
    client, services = miniapp
    _seed_admin(services, 1)
    _seed_user(
        services,
        2,
        username="alice",
        first_name="Alice",
        last_name="Smith",
    )
    headers = _init_headers(1)

    r = client.get("/miniapp/users?q=alice", headers=headers)
    assert r.status_code == 200
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["id"] == 2

    r = client.get("/miniapp/users?q=zzz", headers=headers)
    assert r.status_code == 200
    assert r.json() == {"items": [], "total": 0}

    r = client.post(
        "/miniapp/users",
        headers=headers,
        json={
            "id": 3,
            "username": "@NewUser",
            "first_name": " New ",
            "last_name": "Person",
            "is_admin": False,
            "is_blacklisted": False,
        },
    )
    assert r.status_code == 201
    created = r.json()
    assert created["id"] == 3
    assert created["username"] == "newuser"
    assert created["first_name"] == "New"

    r = client.post(
        "/miniapp/users",
        headers=headers,
        json={"id": 3},
    )
    assert r.status_code == 409

    r = client.patch(
        "/miniapp/users/3",
        headers=headers,
        json={
            "username": None,
            "first_name": "",
            "last_name": None,
        },
    )
    assert r.status_code == 200
    patched = r.json()
    assert patched["username"] is None
    assert patched["first_name"] is None
    assert patched["last_name"] is None

    r = client.patch(
        "/miniapp/users/3",
        headers=headers,
        json={"is_admin": True, "is_blacklisted": True},
    )
    assert r.status_code == 200
    assert r.json()["is_admin"] is True
    assert r.json()["is_blacklisted"] is True
    r = client.get("/miniapp/me", headers=_init_headers(3))
    assert r.status_code == 403

    r = client.patch(
        "/miniapp/users/1",
        headers=headers,
        json={"is_admin": False},
    )
    assert r.status_code == 409
    r = client.patch(
        "/miniapp/users/1",
        headers=headers,
        json={"is_blacklisted": True},
    )
    assert r.status_code == 409
    r = client.get("/miniapp/users/999", headers=headers)
    assert r.status_code == 404
    r = client.patch(
        "/miniapp/users/999",
        headers=headers,
        json={"first_name": "X"},
    )
    assert r.status_code == 404


def test_miniapp_track_acceptance_keeps_timer(miniapp):
    client, services = miniapp
    _seed_admin(services, 1)
    headers = _init_headers(1)
    now_ts = int(time.time())
    close_ts = now_ts + 3600
    services.settings.apply_track_settings(
        TrackSettingsPatch(tracks_close_at_ts=close_ts)
    )

    r = client.put(
        "/miniapp/tracks/acceptance",
        headers=headers,
        json={"enabled": False},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["tracks_accepting_enabled"] is False
    assert data["tracks_accepting"] is False
    assert data["tracks_closed"] is False
    assert data["tracks_close_at_ts"] == close_ts
    assert services.settings.get_tracks_close_ts() == close_ts

    r = client.put(
        "/miniapp/tracks/acceptance",
        headers=headers,
        json={"enabled": True},
    )
    assert r.status_code == 200
    assert r.json()["tracks_accepting"] is True
    assert r.json()["tracks_close_at_ts"] == close_ts

    services.settings.apply_track_settings(
        TrackSettingsPatch(tracks_close_at_ts=1)
    )
    r = client.get("/miniapp/tracks/settings", headers=headers)
    assert r.status_code == 200
    assert r.json()["tracks_closed"] is True
    assert r.json()["tracks_accepting"] is False

    r = client.put(
        "/miniapp/tracks/acceptance",
        headers=headers,
        json={"enabled": True},
    )
    assert r.status_code == 200
    assert r.json()["tracks_accepting_enabled"] is True
    assert r.json()["tracks_accepting"] is False
    assert r.json()["tracks_close_at_ts"] == 1


def test_miniapp_finance_manual_statement_and_cancel(miniapp, monkeypatch):
    client, services = miniapp
    monkeypatch.setenv("GUEST_FEE_AMOUNT", "5000")
    monkeypatch.setenv("GUEST_FEE_CURRENCY", "KZT")
    monkeypatch.setenv("GUEST_FEE_TOLERANCE_PERCENT", "10")
    _seed_admin(services, 1)
    _seed_user(services, 2, username="alice", first_name="Alice")
    _seed_user(services, 3, username="bob", first_name="Bob")
    _seed_user(services, 4, username="carol", first_name="Carol")
    headers = _init_headers(1)

    r = client.get("/miniapp/finance", headers=headers)
    assert r.status_code == 200
    summary = r.json()
    assert summary["available"] is True
    assert summary["fee_amount_minor"] == 500000
    assert summary["currency"] == "KZT"
    assert summary["unpaid_count"] == 3

    r = client.post(
        "/miniapp/finance/manual/lookup",
        headers=headers,
        json={"query": "Alice"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["candidate"]["user_id"] == 2

    r = client.post(
        "/miniapp/finance/manual/payments",
        headers=headers,
        json={"query": "Alice", "user_id": 3},
    )
    assert r.status_code == 409

    r = client.post(
        "/miniapp/finance/manual/payments",
        headers=headers,
        json={"query": "Alice", "user_id": 2},
    )
    assert r.status_code == 200
    action = r.json()
    assert action["status"] == "created"
    assert action["payment"]["user_id"] == 2
    assert action["payment"]["source"] == "manual"

    r = client.post(
        "/miniapp/finance/manual/payments",
        headers=headers,
        json={"query": "Alice", "user_id": 2},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "already_paid"

    layout = """
    Дата Сумма Операция Детали
    25.12.26 + 10 000,00 ₸ Пополнение Bob
    25.12.26 + 5 000,00 ₸ Пополнение Alice
    25.12.26 + 5 000,00 ₸ Пополнение Unknown Person
    """
    parsed = parse_statement_text(layout)
    workflow = services.guest_payments_workflow

    def fake_prepare(data, fee, **kwargs):
        return workflow.review_statement(parsed, fee)

    monkeypatch.setattr(workflow, "prepare_statement_pdf", fake_prepare)
    r = client.post(
        "/miniapp/finance/statements/analyze",
        headers=headers,
        files={"file": ("statement.pdf", b"%PDF-1.4 fake", "application/pdf")},
    )
    assert r.status_code == 200
    analysis = r.json()
    statuses = {row["status"] for row in analysis["rows"]}
    assert "pending" in statuses
    assert "already_paid" in statuses
    assert "name_not_found" in statuses
    pending = next(row for row in analysis["rows"] if row["status"] == "pending")
    assert pending["candidate"]["user_id"] == 3
    assert pending["guests_covered"] == 2
    assert pending["amount_minor"] == 1000000
    assert pending["currency"] == "KZT"

    r = client.post(
        "/miniapp/finance/statements/confirm",
        headers=headers,
        json={
            "user_id": 3,
            "amount_minor": 5500000,
            "currency": "KZT",
            "guests_covered": 2,
            "details": "Bob",
        },
    )
    assert r.status_code == 422

    r = client.post(
        "/miniapp/finance/statements/confirm",
        headers=headers,
        json={
            "user_id": 3,
            "amount_minor": 1000000,
            "currency": "KZT",
            "guests_covered": 2,
            "details": "Bob",
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "created"
    assert r.json()["payment"]["second_user"] is None

    r = client.post(
        "/miniapp/finance/statements/confirm",
        headers=headers,
        json={
            "user_id": 3,
            "amount_minor": 1000000,
            "currency": "KZT",
            "guests_covered": 2,
            "details": "Bob",
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "already_paid"

    r = client.get("/miniapp/finance/payments", headers=headers)
    assert r.status_code == 200
    page = r.json()
    assert page["total"] == 2
    statement_payment = next(
        item for item in page["items"] if item["source"] == "pdf"
    )
    assert statement_payment["guests_covered"] == 2
    assert statement_payment["second_user"] is None

    payment_id = statement_payment["id"]
    r = client.post(
        f"/miniapp/finance/payments/{payment_id}/second-user/lookup",
        headers=headers,
        json={"query": "Carol"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["candidate"]["user_id"] == 4

    r = client.post(
        f"/miniapp/finance/payments/{payment_id}/second-user",
        headers=headers,
        json={"user_id": 4},
    )
    assert r.status_code == 200
    assert r.json()["second_user"]["id"] == 4

    r = client.get(f"/miniapp/finance/payments/{payment_id}", headers=headers)
    assert r.status_code == 200
    assert r.json()["second_user_id"] == 4

    r = client.post(
        f"/miniapp/finance/payments/{payment_id}/cancel", headers=headers
    )
    assert r.status_code == 200
    assert r.json()["cancelled_at"] is not None
    r = client.get(f"/miniapp/finance/payments/{payment_id}", headers=headers)
    assert r.status_code == 404

    r = client.get("/miniapp/finance", headers=headers)
    assert r.status_code == 200
    assert r.json()["unpaid_count"] == 2
    assert r.json()["payments_count"] == 1

    r = client.get("/miniapp/finance/unpaid", headers=headers)
    assert r.status_code == 200
    assert {item["id"] for item in r.json()["items"]} == {3, 4}

    r = client.post(
        "/miniapp/finance/unpaid/3/pay", headers=headers
    )
    assert r.status_code == 200
    paid = r.json()
    assert paid["status"] == "created"
    assert paid["payment"]["user_id"] == 3
    assert paid["payment"]["amount_minor"] == 500000
    assert paid["payment"]["source"] == "manual"
    assert paid["payment"]["payer_details"] == "Bob @bob"

    r = client.post(
        "/miniapp/finance/unpaid/3/pay", headers=headers
    )
    assert r.status_code == 200
    assert r.json()["status"] == "already_paid"

    r = client.post(
        "/miniapp/finance/unpaid/999/pay", headers=headers
    )
    assert r.status_code == 404
    r = client.post(
        "/miniapp/finance/unpaid/1/pay", headers=headers
    )
    assert r.status_code == 409

    r = client.get("/miniapp/finance", headers=headers)
    assert r.status_code == 200
    assert r.json()["unpaid_count"] == 1
    assert r.json()["payments_count"] == 2

    r = client.post(
        "/miniapp/finance/statements/analyze",
        headers=headers,
        files={"file": ("statement.txt", b"%PDF-1.4 fake", "text/plain")},
    )
    assert r.status_code == 422
    r = client.post(
        "/miniapp/finance/statements/analyze",
        headers=headers,
        files={"file": ("statement.pdf", b"not a pdf", "application/pdf")},
    )
    assert r.status_code == 422


def test_miniapp_finance_settings(miniapp, monkeypatch):
    client, services = miniapp
    monkeypatch.setenv("GUEST_FEE_AMOUNT", "")
    monkeypatch.setenv("GUEST_FEE_CURRENCY", "KZT")
    monkeypatch.setenv("GUEST_FEE_TOLERANCE_PERCENT", "10")
    _seed_admin(services, 1)
    headers = _init_headers(1)

    r = client.get("/miniapp/finance/settings", headers=headers)
    assert r.status_code == 200
    assert r.json() == {
        "fee_amount": "",
        "tolerance_percent": "10",
        "currency": "KZT",
        "available": False,
    }

    r = client.put(
        "/miniapp/finance/settings",
        headers=headers,
        json={"fee_amount": "7500", "tolerance_percent": "15"},
    )
    assert r.status_code == 200
    assert r.json() == {
        "fee_amount": "7500",
        "tolerance_percent": "15",
        "currency": "KZT",
        "available": True,
    }

    r = client.get("/miniapp/finance", headers=headers)
    assert r.status_code == 200
    assert r.json()["available"] is True
    assert r.json()["fee_amount_minor"] == 750000
    assert r.json()["tolerance_percent"] == "15"

    r = client.put(
        "/miniapp/finance/settings",
        headers=headers,
        json={"fee_amount": "7500", "tolerance_percent": "50"},
    )
    assert r.status_code == 422
    assert "Отклонение" in r.json()["detail"]

    r = client.put(
        "/miniapp/finance/settings",
        headers=headers,
        json={"fee_amount": "abc", "tolerance_percent": "10"},
    )
    assert r.status_code == 422

    r = client.get("/miniapp/finance/settings", headers=headers)
    assert r.status_code == 200
    assert r.json()["fee_amount"] == "7500"
    assert r.json()["tolerance_percent"] == "15"

    # DB settings override env values.
    monkeypatch.setenv("GUEST_FEE_AMOUNT", "5000")
    monkeypatch.setenv("GUEST_FEE_TOLERANCE_PERCENT", "10")
    fee = services.settings.get_guest_fee_config()
    assert fee is not None
    assert fee.amount_minor == 750000
    assert str(fee.tolerance_percent) == "15"


def test_miniapp_api_tokens_list_and_create(miniapp, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "")
    client, services = miniapp
    _seed_admin(services, 1)
    headers = _init_headers(1)

    r = client.get("/miniapp/api-tokens", headers=headers)
    assert r.status_code == 200
    payload = r.json()
    assert payload["total"] == 1
    seeded = payload["items"][0]
    assert set(seeded.keys()) == {
        "id",
        "name",
        "created_at",
        "is_protected",
    }
    assert seeded["name"] == "test"
    assert seeded["is_protected"] is False
    assert seeded["created_at"]

    raw_token = "ab" * 32
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    r = client.post(
        "/miniapp/api-tokens",
        headers=headers,
        json={"name": "  OBS overlay  ", "token_hash": token_hash},
    )
    assert r.status_code == 201
    created = r.json()
    assert set(created.keys()) == {
        "id",
        "name",
        "created_at",
        "is_protected",
    }
    assert created["name"] == "OBS overlay"
    assert created["is_protected"] is False
    assert created["created_at"]

    with services.db.session() as s:
        row = s.get(ApiToken, created["id"])
        assert row is not None
        assert row.token_hash == token_hash
        assert row.label == "OBS overlay"

    r = client.get("/miniapp/api-tokens", headers=headers)
    assert r.status_code == 200
    payload = r.json()
    assert payload["total"] == 2
    assert payload["items"][0]["id"] == created["id"]
    for item in payload["items"]:
        assert set(item.keys()) == {
            "id",
            "name",
            "created_at",
            "is_protected",
        }
        assert "token_hash" not in item
        assert "token" not in item

    r = client.get(
        "/users", headers={"Authorization": f"Bearer {raw_token}"}
    )
    assert r.status_code == 200
    r = client.get("/users", headers={"X-API-Token": raw_token})
    assert r.status_code == 200


def test_miniapp_api_tokens_validation_and_conflicts(miniapp, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "")
    client, services = miniapp
    _seed_admin(services, 1)
    headers = _init_headers(1)
    valid_hash = hashlib.sha256(b"token-one").hexdigest()

    for payload in (
        {"name": "OK", "token_hash": "abc"},
        {"name": "OK", "token_hash": "A" * 64},
        {"name": "OK", "token_hash": "g" * 64},
        {"name": "OK", "token_hash": valid_hash + "0"},
        {"name": "OK", "token_hash": valid_hash, "extra": True},
    ):
        r = client.post("/miniapp/api-tokens", headers=headers, json=payload)
        assert r.status_code == 422, payload

    for name in ("", "   ", "x" * 101, "env:BOT_API_TOKEN"):
        r = client.post(
            "/miniapp/api-tokens",
            headers=headers,
            json={"name": name, "token_hash": valid_hash},
        )
        assert r.status_code == 422, name

    r = client.post(
        "/miniapp/api-tokens",
        headers=headers,
        json={"name": "First", "token_hash": valid_hash},
    )
    assert r.status_code == 201

    r = client.post(
        "/miniapp/api-tokens",
        headers=headers,
        json={
            "name": "  First  ",
            "token_hash": hashlib.sha256(b"token-two").hexdigest(),
        },
    )
    assert r.status_code == 409
    assert "имен" in r.json()["detail"].lower()

    r = client.post(
        "/miniapp/api-tokens",
        headers=headers,
        json={"name": "Second", "token_hash": valid_hash},
    )
    assert r.status_code == 409
    assert "хеш" in r.json()["detail"].lower()


def test_miniapp_api_tokens_delete(miniapp, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "")
    client, services = miniapp
    _seed_admin(services, 1)
    headers = _init_headers(1)
    raw_token = "cd" * 32
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    r = client.post(
        "/miniapp/api-tokens",
        headers=headers,
        json={"name": "To delete", "token_hash": token_hash},
    )
    assert r.status_code == 201
    token_id = r.json()["id"]

    r = client.get(
        "/users", headers={"Authorization": f"Bearer {raw_token}"}
    )
    assert r.status_code == 200

    r = client.delete(f"/miniapp/api-tokens/{token_id}", headers=headers)
    assert r.status_code == 204
    assert r.content == b""

    r = client.get(
        "/users", headers={"Authorization": f"Bearer {raw_token}"}
    )
    assert r.status_code == 401

    r = client.delete(f"/miniapp/api-tokens/{token_id}", headers=headers)
    assert r.status_code == 404


def test_miniapp_api_tokens_env_protection(miniapp, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "env-secret-token")
    client, services = miniapp
    _seed_admin(services, 1)
    headers = _init_headers(1)
    env_hash = hashlib.sha256(b"env-secret-token").hexdigest()
    old_hash = hashlib.sha256(b"old-env-token").hexdigest()
    with services.db.session() as s:
        env_row = ApiToken(
            token_hash=env_hash, label="env:BOT_API_TOKEN"
        )
        old_row = ApiToken(
            token_hash=old_hash, label="env:BOT_API_TOKEN"
        )
        s.add_all([env_row, old_row])
        s.commit()
        env_id = int(env_row.id)
        old_id = int(old_row.id)

    r = client.get("/miniapp/api-tokens", headers=headers)
    assert r.status_code == 200
    items = {item["id"]: item for item in r.json()["items"]}
    assert items[env_id]["is_protected"] is True
    assert items[env_id]["name"] == "env:BOT_API_TOKEN"
    assert items[old_id]["is_protected"] is False

    r = client.delete(f"/miniapp/api-tokens/{env_id}", headers=headers)
    assert r.status_code == 409
    assert "BOT_API_TOKEN" in r.json()["detail"]
    with services.db.session() as s:
        assert s.get(ApiToken, env_id) is not None

    r = client.get(
        "/users", headers={"Authorization": "Bearer env-secret-token"}
    )
    assert r.status_code == 200
    r = client.get(
        "/users", headers={"Authorization": "Bearer old-env-token"}
    )
    assert r.status_code == 200

    r = client.delete(f"/miniapp/api-tokens/{old_id}", headers=headers)
    assert r.status_code == 204
    with services.db.session() as s:
        assert s.get(ApiToken, old_id) is None

    r = client.get(
        "/users", headers={"Authorization": "Bearer old-env-token"}
    )
    assert r.status_code == 401


def test_miniapp_api_tokens_auth_checks(miniapp, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "")
    client, services = miniapp
    _seed_admin(services, 1)
    _seed_admin(services, 2, is_admin=False)
    payload = {
        "name": "Denied",
        "token_hash": "a" * 64,
    }

    for method, path in (
        ("get", "/miniapp/api-tokens"),
        ("post", "/miniapp/api-tokens"),
        ("delete", "/miniapp/api-tokens/1"),
    ):
        kwargs = {"json": payload} if method == "post" else {}
        r = getattr(client, method)(path, **kwargs)
        assert r.status_code == 401
        r = getattr(client, method)(
            path, headers=_init_headers(2), **kwargs
        )
        assert r.status_code == 403

    r = client.get("/miniapp/api-tokens", headers=_init_headers(1))
    assert r.status_code == 200
