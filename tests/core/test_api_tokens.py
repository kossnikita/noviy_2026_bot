from __future__ import annotations

import pytest

from core.context import build_services
from core.errors import ServiceError
from core.models import ApiToken
from core.security import hash_token


def _raw_hash(value: str) -> str:
    return hash_token(value)


def test_api_token_service_create_list_delete(db, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "")
    services = build_services(db)
    tokens = services.api_tokens
    assert tokens.list_tokens() == []

    created = tokens.create_token("  OBS overlay  ", _raw_hash("token-one"))
    assert created.id > 0
    assert created.name == "OBS overlay"
    assert created.created_at is not None
    assert created.is_protected is False
    assert not hasattr(created, "token_hash")

    with db.session() as s:
        row = s.get(ApiToken, created.id)
        assert row is not None
        assert row.token_hash == _raw_hash("token-one")
        assert row.label == "OBS overlay"

    second = tokens.create_token("Bot", _raw_hash("token-two"))
    listed = tokens.list_tokens()
    assert [item.id for item in listed] == [second.id, created.id]
    assert [item.name for item in listed] == ["Bot", "OBS overlay"]
    assert all(item.is_protected is False for item in listed)

    deleted = tokens.delete_token(created.id)
    assert deleted.id == created.id
    assert deleted.name == "OBS overlay"
    assert [item.id for item in tokens.list_tokens()] == [second.id]

    with pytest.raises(ServiceError) as exc:
        tokens.delete_token(created.id)
    assert exc.value.status_code == 404


def test_api_token_service_legacy_label_fallback(db, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "")
    services = build_services(db)
    with db.session() as s:
        row = ApiToken(token_hash=_raw_hash("legacy"), label=None)
        s.add(row)
        s.commit()
        token_id = int(row.id)

    listed = services.api_tokens.list_tokens()
    assert len(listed) == 1
    assert listed[0].id == token_id
    assert listed[0].name == f"token #{token_id}"
    assert listed[0].is_protected is False


@pytest.mark.parametrize(
    "name",
    ["", "   ", "x" * 101, "env:BOT_API_TOKEN"],
)
def test_api_token_service_rejects_invalid_names(db, name):
    services = build_services(db)
    with pytest.raises(ServiceError) as exc:
        services.api_tokens.create_token(name, _raw_hash("token"))
    assert exc.value.status_code == 422


@pytest.mark.parametrize(
    "token_hash",
    [
        "",
        "abc",
        "a" * 63,
        "a" * 65,
        "A" * 64,
        "g" * 64,
        "a" * 64 + "\n",
    ],
)
def test_api_token_service_rejects_invalid_hashes(db, token_hash):
    services = build_services(db)
    with pytest.raises(ServiceError) as exc:
        services.api_tokens.create_token("Name", token_hash)
    assert exc.value.status_code == 422


def test_api_token_service_rejects_duplicates(db, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "")
    services = build_services(db)
    first_hash = _raw_hash("first")
    services.api_tokens.create_token("  First  ", first_hash)

    with pytest.raises(ServiceError) as exc:
        services.api_tokens.create_token("First", _raw_hash("second"))
    assert exc.value.status_code == 409

    with pytest.raises(ServiceError) as exc:
        services.api_tokens.create_token("Second", first_hash)
    assert exc.value.status_code == 409


def test_api_token_service_env_token_protection(db, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "env-secret-token")
    services = build_services(db)
    env_hash = _raw_hash("env-secret-token")
    old_env_hash = _raw_hash("old-env-token")
    with db.session() as s:
        env_row = ApiToken(
            token_hash=env_hash, label="env:BOT_API_TOKEN"
        )
        old_env_row = ApiToken(
            token_hash=old_env_hash, label="env:BOT_API_TOKEN"
        )
        s.add_all([env_row, old_env_row])
        s.commit()
        env_id = int(env_row.id)
        old_id = int(old_env_row.id)

    listed = {item.id: item for item in services.api_tokens.list_tokens()}
    assert listed[env_id].is_protected is True
    assert listed[env_id].name == "env:BOT_API_TOKEN"
    assert listed[old_id].is_protected is False

    with pytest.raises(ServiceError) as exc:
        services.api_tokens.delete_token(env_id)
    assert exc.value.status_code == 409
    with db.session() as s:
        assert s.get(ApiToken, env_id) is not None

    deleted = services.api_tokens.delete_token(old_id)
    assert deleted.id == old_id
    with db.session() as s:
        assert s.get(ApiToken, old_id) is None


def test_api_token_service_created_env_hash_is_protected(db, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "env-secret-token")
    services = build_services(db)
    created = services.api_tokens.create_token(
        "Current env", _raw_hash("env-secret-token")
    )
    assert created.is_protected is True
    with pytest.raises(ServiceError) as exc:
        services.api_tokens.delete_token(created.id)
    assert exc.value.status_code == 409


def test_api_token_service_env_unset_unprotects_legacy_env_row(db, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "")
    services = build_services(db)
    with db.session() as s:
        row = ApiToken(
            token_hash=_raw_hash("old-env-token"),
            label="env:BOT_API_TOKEN",
        )
        s.add(row)
        s.commit()
        row_id = int(row.id)

    listed = services.api_tokens.list_tokens()
    assert listed[0].is_protected is False
    assert services.api_tokens.delete_token(row_id).id == row_id
