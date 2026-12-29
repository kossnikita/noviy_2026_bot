from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from core.context import build_services
from core.models import ApiToken

API_TOKEN = "EXTERNAL_API_TOKEN"


@pytest.fixture()
def api(db, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "")
    services = build_services(db)
    app = create_app(services=services)
    token_hash = hashlib.sha256(API_TOKEN.encode("utf-8")).hexdigest()
    with db.session() as s:
        s.add(ApiToken(token_hash=token_hash, label="test"))
        s.commit()
    client = TestClient(app)
    client.headers.update({"Authorization": f"Bearer {API_TOKEN}"})
    return client, services


def test_api_tokens_requires_token(db, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "")
    services = build_services(db)
    client = TestClient(create_app(services=services))
    r = client.get("/api-tokens")
    assert r.status_code == 401


def test_api_tokens_list_and_create(api):
    client, services = api

    r = client.get("/api-tokens")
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
        "/api-tokens",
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

    r = client.get("/api-tokens")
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

    r = client.get("/users", headers={"Authorization": f"Bearer {raw_token}"})
    assert r.status_code == 200
    r = client.get("/users", headers={"X-API-Token": raw_token})
    assert r.status_code == 200


def test_api_tokens_validation_and_conflicts(api):
    client, services = api
    valid_hash = hashlib.sha256(b"token-one").hexdigest()

    for payload in (
        {"name": "OK", "token_hash": "abc"},
        {"name": "OK", "token_hash": "A" * 64},
        {"name": "OK", "token_hash": "g" * 64},
        {"name": "OK", "token_hash": valid_hash + "0"},
        {"name": "OK", "token_hash": valid_hash, "extra": True},
    ):
        r = client.post("/api-tokens", json=payload)
        assert r.status_code == 422, payload

    for name in ("", "   ", "x" * 101, "env:BOT_API_TOKEN"):
        r = client.post(
            "/api-tokens",
            json={"name": name, "token_hash": valid_hash},
        )
        assert r.status_code == 422, name

    r = client.post(
        "/api-tokens",
        json={"name": "First", "token_hash": valid_hash},
    )
    assert r.status_code == 201

    r = client.post(
        "/api-tokens",
        json={
            "name": "  First  ",
            "token_hash": hashlib.sha256(b"token-two").hexdigest(),
        },
    )
    assert r.status_code == 409
    assert "имен" in r.json()["detail"].lower()

    r = client.post(
        "/api-tokens",
        json={"name": "Second", "token_hash": valid_hash},
    )
    assert r.status_code == 409
    assert "хеш" in r.json()["detail"].lower()


def test_api_tokens_delete(api):
    client, services = api
    raw_token = "cd" * 32
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    r = client.post(
        "/api-tokens",
        json={"name": "To delete", "token_hash": token_hash},
    )
    assert r.status_code == 201
    token_id = r.json()["id"]

    r = client.get("/users", headers={"Authorization": f"Bearer {raw_token}"})
    assert r.status_code == 200

    r = client.delete(f"/api-tokens/{token_id}")
    assert r.status_code == 204
    assert r.content == b""

    r = client.get("/users", headers={"Authorization": f"Bearer {raw_token}"})
    assert r.status_code == 401

    r = client.delete(f"/api-tokens/{token_id}")
    assert r.status_code == 404


def test_api_tokens_env_protection(api, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "env-secret-token")
    client, services = api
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

    r = client.get("/api-tokens")
    assert r.status_code == 200
    items = {item["id"]: item for item in r.json()["items"]}
    assert items[env_id]["is_protected"] is True
    assert items[env_id]["name"] == "env:BOT_API_TOKEN"
    assert items[old_id]["is_protected"] is False

    r = client.delete(f"/api-tokens/{env_id}")
    assert r.status_code == 409
    assert "BOT_API_TOKEN" in r.json()["detail"]
    with services.db.session() as s:
        assert s.get(ApiToken, env_id) is not None

    r = client.delete(f"/api-tokens/{old_id}")
    assert r.status_code == 204
    with services.db.session() as s:
        assert s.get(ApiToken, old_id) is None
