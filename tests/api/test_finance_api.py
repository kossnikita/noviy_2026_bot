from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from core.context import build_services
from core.models import ApiToken
from core.services.guest_payments import parse_statement_text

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


def _make_collection(
    services,
    *,
    title: str = "Дом",
    fee_amount: str = "5000",
    currency: str = "KZT",
    tolerance_percent: str = "10",
    reminders_enabled: bool = False,
):
    return services.collections.create_collection(
        title=title,
        fee_amount=fee_amount,
        currency=currency,
        tolerance_percent=tolerance_percent,
        reminders_enabled=reminders_enabled,
    )


def test_finance_requires_token(db, monkeypatch):
    monkeypatch.setenv("BOT_API_TOKEN", "")
    services = build_services(db)
    client = TestClient(create_app(services=services))
    r = client.get("/finance/collections")
    assert r.status_code == 401


def test_finance_collections_crud_and_validation(api):
    client, services = api

    r = client.get("/finance/collections")
    assert r.status_code == 200
    assert r.json() == []

    invalid_payloads = [
        {"title": "X", "fee_amount": "5000", "currency": "ABC",
         "tolerance_percent": "10"},
        {"title": "X", "fee_amount": "5000", "currency": "KZT",
         "tolerance_percent": "50"},
        {"title": "   ", "fee_amount": "5000", "currency": "KZT",
         "tolerance_percent": "10"},
        {"title": "X", "fee_amount": "0", "currency": "KZT",
         "tolerance_percent": "10"},
        {"title": "X", "fee_amount": "5000", "currency": "KZ",
         "tolerance_percent": "10"},
    ]
    for payload in invalid_payloads:
        r = client.post("/finance/collections", json=payload)
        assert r.status_code == 422, payload

    r = client.post(
        "/finance/collections",
        json={
            "title": "  Дом  ",
            "fee_amount": "5 000,50",
            "currency": "kzt",
            "tolerance_percent": "10",
        },
    )
    assert r.status_code == 201
    created = r.json()
    collection_id = created["id"]
    assert created["title"] == "Дом"
    assert created["fee_amount_minor"] == 500050
    assert created["fee_amount"] == "5000,5"
    assert created["currency"] == "KZT"
    assert created["tolerance_percent"] == "10"
    assert created["reminders_enabled"] is False
    assert created["created_by"] is None
    assert created["participants_count"] == 0
    assert created["paid_count"] == 0
    assert created["unpaid_count"] == 0
    assert created["total_minor"] == 0

    r = client.get(f"/finance/collections/{collection_id}")
    assert r.status_code == 200
    assert r.json()["id"] == collection_id
    r = client.get("/finance/collections/999")
    assert r.status_code == 404

    r = client.patch(f"/finance/collections/{collection_id}", json={})
    assert r.status_code == 422
    for payload in (
        {"title": None},
        {"fee_amount": None},
        {"tolerance_percent": None},
        {"reminders_enabled": None},
        {"currency": "USD"},
    ):
        r = client.patch(
            f"/finance/collections/{collection_id}", json=payload
        )
        assert r.status_code == 422, payload

    r = client.patch(
        f"/finance/collections/{collection_id}",
        json={
            "title": "Сбор",
            "fee_amount": "6000",
            "tolerance_percent": "15",
            "reminders_enabled": True,
        },
    )
    assert r.status_code == 200
    updated = r.json()
    assert updated["title"] == "Сбор"
    assert updated["fee_amount_minor"] == 600000
    assert updated["tolerance_percent"] == "15"
    assert updated["reminders_enabled"] is True
    assert updated["currency"] == "KZT"

    r = client.patch(
        f"/finance/collections/{collection_id}",
        json={"tolerance_percent": "50"},
    )
    assert r.status_code == 422
    assert "отклонение" in r.json()["detail"]

    r = client.get("/finance/collections")
    assert r.status_code == 200
    items = r.json()
    assert [item["id"] for item in items] == [collection_id]
    assert items[0]["fee_amount_minor"] == 600000

    r = client.patch(
        "/finance/collections/999", json={"title": "X"}
    )
    assert r.status_code == 404


def test_finance_collection_participants_and_copy(api):
    client, services = api
    _seed_user(services, 2, username="alice", first_name="Alice")
    _seed_user(services, 3, username="bob", first_name="Bob")
    _seed_user(services, 5, username="dave", first_name="Dave")
    first = _make_collection(services, title="Первый").id
    second = _make_collection(services, title="Второй").id

    r = client.post(
        f"/finance/collections/{first}/participants", json={"user_id": 2}
    )
    assert r.status_code == 200
    assert r.json()["participants_count"] == 1
    r = client.post(
        f"/finance/collections/{first}/participants", json={"user_id": 2}
    )
    assert r.status_code == 200
    assert r.json()["participants_count"] == 1
    r = client.post(
        f"/finance/collections/{first}/participants", json={"user_id": 999}
    )
    assert r.status_code == 404
    r = client.post(
        "/finance/collections/999/participants", json={"user_id": 2}
    )
    assert r.status_code == 404

    r = client.get(f"/finance/collections/{first}/participants")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == 2
    assert body["items"][0]["paid"] is False
    r = client.get(
        f"/finance/collections/{first}/participants", params={"q": "alice"}
    )
    assert r.json()["total"] == 1
    r = client.get(
        f"/finance/collections/{first}/participants", params={"q": "2"}
    )
    assert r.json()["total"] == 1

    r = client.delete(f"/finance/collections/{first}/participants/2")
    assert r.status_code == 204
    r = client.delete(f"/finance/collections/{first}/participants/2")
    assert r.status_code == 204
    r = client.get(f"/finance/collections/{first}/participants")
    assert r.json()["total"] == 0
    r = client.delete("/finance/collections/999/participants/2")
    assert r.status_code == 404

    for uid in (2, 3):
        client.post(
            f"/finance/collections/{first}/participants",
            json={"user_id": uid},
        )
    for uid in (3, 5):
        client.post(
            f"/finance/collections/{second}/participants",
            json={"user_id": uid},
        )
    r = client.post(
        f"/finance/collections/{first}/participants/copy-from/{second}"
    )
    assert r.status_code == 200
    assert r.json() == {"added": 1}
    r = client.post(
        f"/finance/collections/{first}/participants/copy-from/{second}"
    )
    assert r.status_code == 200
    assert r.json() == {"added": 0}
    r = client.post(
        f"/finance/collections/{first}/participants/copy-from/{first}"
    )
    assert r.status_code == 422
    r = client.post(
        f"/finance/collections/{first}/participants/copy-from/999"
    )
    assert r.status_code == 404

    # Removal is blocked while the participant has an active payment.
    services.guest_payments_workflow.confirm_manual_user_payment(
        first,
        user_id=2,
        actor_id=None,
        payer_details="Alice",
    )
    r = client.delete(f"/finance/collections/{first}/participants/2")
    assert r.status_code == 409


def test_finance_scoped_manual_statement_and_cancel(api, monkeypatch):
    client, services = api
    _seed_user(services, 1, username="admin", first_name="Admin")
    _seed_user(services, 2, username="alice", first_name="Alice")
    _seed_user(services, 3, username="bob", first_name="Bob")
    _seed_user(services, 4, username="carol", first_name="Carol")
    _seed_user(services, 5, username="dave", first_name="Dave")
    collection = _make_collection(
        services,
        title="Дом",
        fee_amount="5000",
        reminders_enabled=True,
    )
    cid = int(collection.id)
    for uid in (1, 2, 3, 4):
        services.collections.add_participant(cid, uid)
    other = _make_collection(services, title="Другой")
    other_id = int(other.id)
    services.collections.add_participant(other_id, 2)
    base = f"/finance/collections/{cid}"

    r = client.get(f"{base}/summary")
    assert r.status_code == 200
    summary = r.json()
    assert summary["id"] == cid
    assert summary["title"] == "Дом"
    assert summary["fee_amount_minor"] == 500000
    assert summary["currency"] == "KZT"
    assert summary["tolerance_percent"] == "10"
    assert summary["reminders_enabled"] is True
    assert summary["unique_payers"] == 0
    assert summary["payments_count"] == 0
    assert summary["anonymous_halves"] == 0
    assert summary["total_minor"] == 0
    assert summary["participants_count"] == 4
    assert summary["paid_count"] == 0
    assert summary["unpaid_count"] == 4
    r = client.get("/finance/collections/999/summary")
    assert r.status_code == 404

    r = client.post(f"{base}/manual/lookup", json={"query": "Alice"})
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["candidate"]["user_id"] == 2
    r = client.post(f"{base}/manual/lookup", json={"query": "Dave"})
    assert r.status_code == 200
    assert r.json()["status"] == "not_participant"
    assert r.json()["reason"] == "не участник сбора"
    assert r.json()["candidate"]["user_id"] == 5

    r = client.post(
        f"{base}/manual/payments", json={"query": "Dave", "user_id": 5}
    )
    assert r.status_code == 404
    r = client.post(
        f"{base}/manual/payments", json={"query": "Alice", "user_id": 3}
    )
    assert r.status_code == 409
    r = client.post(
        f"{base}/manual/payments", json={"query": "Alice", "user_id": 2}
    )
    assert r.status_code == 200
    action = r.json()
    assert action["status"] == "created"
    assert action["payment"]["user_id"] == 2
    assert action["payment"]["collection_id"] == cid
    assert action["payment"]["source"] == "manual"
    assert action["payment"]["created_by"] is None
    r = client.post(
        f"{base}/manual/payments", json={"query": "Alice", "user_id": 2}
    )
    assert r.status_code == 200
    assert r.json()["status"] == "already_paid"

    layout = """
    Дата Сумма Операция Детали
    25.12.26 + 10 000,00 ₸ Пополнение Bob
    25.12.26 + 5 000,00 ₸ Пополнение Alice
    25.12.26 + 5 000,00 ₸ Пополнение Unknown Person
    25.12.26 + 5 000,00 ₸ Пополнение Dave
    """
    parsed = parse_statement_text(layout)
    workflow = services.guest_payments_workflow

    def fake_prepare(collection_id, data, fee=None, **kwargs):
        return workflow.review_statement(collection_id, parsed, fee)

    monkeypatch.setattr(workflow, "prepare_statement_pdf", fake_prepare)
    r = client.post(
        f"{base}/statements/analyze",
        files={"file": ("statement.pdf", b"%PDF-1.4 fake", "application/pdf")},
    )
    assert r.status_code == 200
    analysis = r.json()
    statuses = {row["status"] for row in analysis["rows"]}
    assert statuses == {
        "pending",
        "already_paid",
        "name_not_found",
        "not_participant",
    }
    pending = next(row for row in analysis["rows"] if row["status"] == "pending")
    assert pending["candidate"]["user_id"] == 3
    assert pending["guests_covered"] == 2
    assert pending["amount_minor"] == 1000000
    assert pending["currency"] == "KZT"
    non_participant_row = next(
        row for row in analysis["rows"] if row["status"] == "not_participant"
    )
    assert non_participant_row["candidate"]["user_id"] == 5
    assert non_participant_row["reason"] == "не участник сбора"

    r = client.get(f"{base}/summary")
    assert r.json()["unique_payers"] == 1
    assert r.json()["total_minor"] == 500000
    assert r.json()["unpaid_count"] == 3
    r = client.get(f"/finance/collections/{other_id}/summary")
    assert r.json()["unique_payers"] == 0
    assert r.json()["total_minor"] == 0
    assert r.json()["unpaid_count"] == 1

    r = client.post(
        f"{base}/statements/confirm",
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
        f"{base}/statements/confirm",
        json={
            "user_id": 5,
            "amount_minor": 500000,
            "currency": "KZT",
            "guests_covered": 1,
            "details": "Dave",
        },
    )
    assert r.status_code == 409
    r = client.post(
        f"{base}/statements/confirm",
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
    assert r.json()["payment"]["collection_id"] == cid
    assert r.json()["payment"]["second_user"] is None
    assert r.json()["payment"]["created_by"] is None
    r = client.post(
        f"{base}/statements/confirm",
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

    r = client.get(f"{base}/payments")
    assert r.status_code == 200
    page = r.json()
    assert page["total"] == 2
    assert all(item["collection_id"] == cid for item in page["items"])
    statement_payment = next(
        item for item in page["items"] if item["source"] == "pdf"
    )
    assert statement_payment["guests_covered"] == 2
    assert statement_payment["second_user"] is None
    r = client.get(f"/finance/collections/{other_id}/payments")
    assert r.status_code == 200
    assert r.json()["total"] == 0
    r = client.get("/finance/collections/999/payments")
    assert r.status_code == 404

    payment_id = statement_payment["id"]
    r = client.post(
        f"/finance/payments/{payment_id}/second-user/lookup",
        json={"query": "Dave"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "not_participant"
    r = client.post(
        f"/finance/payments/{payment_id}/second-user/lookup",
        json={"query": "Carol"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["candidate"]["user_id"] == 4
    r = client.post(
        f"/finance/payments/{payment_id}/second-user",
        json={"user_id": 5},
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "Пользователь не участвует в сборе"
    r = client.post(
        f"/finance/payments/{payment_id}/second-user",
        json={"user_id": 4},
    )
    assert r.status_code == 200
    assert r.json()["second_user"]["id"] == 4

    r = client.get(f"/finance/payments/{payment_id}")
    assert r.status_code == 200
    assert r.json()["second_user_id"] == 4
    assert r.json()["collection_id"] == cid

    r = client.post(f"/finance/payments/{payment_id}/cancel")
    assert r.status_code == 200
    assert r.json()["cancelled_at"] is not None
    assert r.json()["cancelled_by"] is None
    r = client.get(f"/finance/payments/{payment_id}")
    assert r.status_code == 404

    r = client.get(f"{base}/unpaid")
    assert r.status_code == 200
    unpaid = r.json()
    assert unpaid["total"] == 3
    assert {item["id"] for item in unpaid["items"]} == {1, 3, 4}
    r = client.get(f"/finance/collections/{other_id}/unpaid")
    assert r.status_code == 200
    assert [item["id"] for item in r.json()["items"]] == [2]
    r = client.get("/finance/collections/999/unpaid")
    assert r.status_code == 404

    r = client.post(f"{base}/unpaid/1/pay")
    assert r.status_code == 200
    paid = r.json()
    assert paid["status"] == "created"
    assert paid["payment"]["user_id"] == 1
    assert paid["payment"]["amount_minor"] == 500000
    assert paid["payment"]["source"] == "manual"
    assert paid["payment"]["payer_details"] == "Admin @admin"
    assert paid["payment"]["created_by"] is None
    r = client.post(f"{base}/unpaid/1/pay")
    assert r.status_code == 200
    assert r.json()["status"] == "already_paid"
    r = client.post(f"{base}/unpaid/5/pay")
    assert r.status_code == 409
    assert r.json()["detail"] == "Пользователь не участвует в сборе"
    r = client.post(f"{base}/unpaid/999/pay")
    assert r.status_code == 404
    r = client.post(f"/finance/collections/{other_id}/unpaid/3/pay")
    assert r.status_code == 409

    r = client.get(f"{base}/summary")
    assert r.status_code == 200
    assert r.json()["unique_payers"] == 2
    assert r.json()["payments_count"] == 2
    assert r.json()["paid_count"] == 2
    assert r.json()["unpaid_count"] == 2
    assert r.json()["total_minor"] == 1000000

    r = client.post(
        f"{base}/statements/analyze",
        files={"file": ("statement.txt", b"%PDF-1.4 fake", "text/plain")},
    )
    assert r.status_code == 422
    r = client.post(
        f"{base}/statements/analyze",
        files={"file": ("statement.pdf", b"not a pdf", "application/pdf")},
    )
    assert r.status_code == 422

    # Fee is re-read from the collection on statement confirmation.
    services.collections.update_collection(cid, fee_amount="6000")
    r = client.post(
        f"{base}/statements/confirm",
        json={
            "user_id": 4,
            "amount_minor": 500000,
            "currency": "KZT",
            "guests_covered": 1,
            "details": "Carol",
        },
    )
    assert r.status_code == 422
    r = client.post(
        f"{base}/statements/confirm",
        json={
            "user_id": 4,
            "amount_minor": 600000,
            "currency": "KZT",
            "guests_covered": 1,
            "details": "Carol",
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "created"
