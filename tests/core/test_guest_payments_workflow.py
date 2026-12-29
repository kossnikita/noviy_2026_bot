from __future__ import annotations

import pytest

from core.context import build_services
from core.errors import ServiceError
from core.services.guest_payments import (
    parse_fee_config,
    parse_statement_text,
)


def _setup_services(services, *, fee_amount="5000"):
    users = services.users
    specs = [
        (1, "admin", "Админ", None, True),
        (2, "amir2", "Амир", "Анасян", False),
        (3, "anna", "Анна", "Смирнова", False),
        (4, "ivan", "Иван", "Петров", False),
        (10, "amir", "Амир", "Анасян", False),
        (11, "petr", "Пётр", None, False),
    ]
    for uid, username, first, last, admin in specs:
        users.create_user(
            user_id=uid,
            username=username,
            first_name=first,
            last_name=last,
            is_admin=admin,
            is_blacklisted=(uid == 10),
        )
    collection = services.collections.create_collection(
        title="Дом",
        fee_amount=fee_amount,
        currency="KZT",
        tolerance_percent="10",
    )
    for uid in (1, 3, 4, 10):
        services.collections.add_participant(collection.id, uid)
    fee = parse_fee_config(fee_amount, "KZT", "10")
    return int(collection.id), fee


def test_workflow_review_statement_statuses_and_confirm(db):
    services = build_services(db)
    cid, fee = _setup_services(services)
    payments = services.guest_payments
    workflow = services.guest_payments_workflow

    # Анна уже оплатила ранее.
    payments.record_payment(
        cid, user_id=3, amount_minor=500000, currency="KZT"
    )

    layout = """
25.12.26              + 5 000,00 ₸               Пополнение          Амир А.
25.12.26              + 10 000,00 ₸              Пополнение          Смирнова Анна
25.12.26              + 5 000,00 ₸               Пополнение          Несуществующий
25.12.26              + 262 600,00 ₸             Пополнение          PPWallet
- Сумма заблокирована. Банк ожидает подтверждения от платежной системы.
25.12.26              + 100,00 ₸                 Пополнение          Амир А.
25.12.26              + 5 000,00 $               Пополнение          Амир А.
25.12.26              + 5 000,00 ₸               Пополнение          Пётр
"""
    session = workflow.review_statement(
        cid, parse_statement_text(layout), fee
    )
    assert session.collection_id == cid
    assert session.fee == fee
    statuses = [outcome.status for outcome in session.outcomes]
    assert statuses == [
        "already_paid",
        "name_not_found",
        "blocked",
        "wrong_amount",
        "wrong_currency",
        "not_participant",
    ]
    assert all(o.collection_id == cid for o in session.outcomes)
    not_participant = session.outcomes[-1]
    assert not_participant.reason == "не участник сбора"
    assert not_participant.candidate is not None
    assert not_participant.candidate.user_id == 11
    assert len(session.rows) == 1
    row = session.rows[0]
    assert row.collection_id == cid
    # Primary matching picked participant 10, not non-participant 2.
    assert row.candidate.user_id == 10
    assert row.candidate.is_blacklisted is True
    assert row.guests_covered == 1
    assert row.amount_minor == 500000
    assert session.outcomes[0].status == "already_paid"
    assert session.outcomes[0].candidate is not None
    assert session.outcomes[0].candidate.user_id == 3

    result = workflow.confirm_statement_row(
        cid, row, fee, actor_id=999
    )
    assert result.status == "created"
    assert result.payment is not None
    assert result.payment.collection_id == cid
    payment = payments.get_active_for_user(cid, 10)
    assert payment is not None
    assert payment.amount_minor == 500000
    assert payment.currency == "KZT"
    assert payment.source == "pdf"
    assert payment.guests_covered == 1
    assert payment.created_by == 999


def test_workflow_candidate_lookup_and_manual_confirm(db):
    services = build_services(db)
    cid, fee = _setup_services(services)
    payments = services.guest_payments
    workflow = services.guest_payments_workflow

    assert workflow.find_candidate(cid, "Никто").status == "not_found"

    # Admin is an eligible participant now.
    admin_lookup = workflow.find_candidate(cid, "Админ")
    assert admin_lookup.status == "ok"
    assert admin_lookup.candidate is not None
    assert admin_lookup.candidate.user_id == 1

    # Non-participant is reported as not_participant with candidate.
    fallback = workflow.find_candidate(cid, "Пётр")
    assert fallback.status == "not_participant"
    assert fallback.reason == "не участник сбора"
    assert fallback.candidate is not None
    assert fallback.candidate.user_id == 11

    lookup = workflow.find_candidate(cid, "Иван")
    assert lookup.status == "ok"
    assert lookup.candidate is not None
    assert lookup.candidate.user_id == 4

    result = workflow.confirm_manual_payment(
        cid, "Иван", lookup.candidate, fee, actor_id=999
    )
    assert result.status == "created"
    payment = payments.get_active_for_user(cid, 4)
    assert payment is not None
    assert payment.source == "manual"
    assert payment.payer_details == "Иван"
    assert payment.amount_minor == 500000
    assert payment.currency == "KZT"
    assert payment.guests_covered == 1

    assert workflow.find_candidate(cid, "Иван").status == "already_paid"

    second = workflow.find_second_candidate(cid, "Иван", first_user_id=4)
    assert second.status == "same_as_first"
    assert second.candidate is not None
    assert second.candidate.user_id == 4

    second_paid = workflow.find_second_candidate(
        cid, "Иван", first_user_id=10
    )
    assert second_paid.status == "already_paid"

    second_ok = workflow.find_second_candidate(
        cid, "Амир", first_user_id=4
    )
    assert second_ok.status == "ok"
    assert second_ok.candidate is not None
    assert second_ok.candidate.user_id == 10

    second_not_participant = workflow.find_second_candidate(
        cid, "Пётр", first_user_id=4
    )
    assert second_not_participant.status == "not_participant"

    page = workflow.list_paid_page(cid, limit=10, offset=0)
    assert page.total == 1
    assert {item.payment.user_id for item in page.items} == {4}
    assert all(item.first_user is not None for item in page.items)


def test_primary_matching_prefers_participant_and_fallback_is_lazy(
    db, monkeypatch
):
    services = build_services(db)
    cid, fee = _setup_services(services)
    workflow = services.guest_payments_workflow
    calls = 0
    real_load = workflow._load_all_users

    def counted_load():
        nonlocal calls
        calls += 1
        return real_load()

    monkeypatch.setattr(workflow, "_load_all_users", counted_load)

    # Participant 10 wins even though non-participant 2 also matches "Амир"
    # and has a lower id.
    lookup = workflow.find_candidate(cid, "Амир")
    assert lookup.status == "ok"
    assert lookup.candidate is not None
    assert lookup.candidate.user_id == 10
    assert calls == 0

    # No fallback load when all statement rows match participants.
    layout = (
        "25.12.26 + 5 000,00 ₸ Пополнение Иван Петров\n"
    )
    session = workflow.review_statement(
        cid, parse_statement_text(layout), fee
    )
    assert [row.candidate.user_id for row in session.rows] == [4]
    assert calls == 0

    # Fallback happens lazily for unknown to participants names.
    fallback = workflow.find_candidate(cid, "Пётр")
    assert fallback.status == "not_participant"
    assert calls == 1
    assert fallback.candidate is not None
    assert fallback.candidate.user_id == 11


def test_already_paid_is_scoped_to_collection(db):
    services = build_services(db)
    cid, fee = _setup_services(services)
    other = services.collections.create_collection(
        title="Второй",
        fee_amount="5000",
        currency="KZT",
        tolerance_percent="10",
    )
    for uid in (4,):
        services.collections.add_participant(int(other.id), uid)
    payments = services.guest_payments
    workflow = services.guest_payments_workflow
    lookup = workflow.find_candidate(cid, "Иван")
    assert lookup.candidate is not None
    payments.record_payment(
        cid, user_id=4, amount_minor=500000, currency="KZT"
    )
    assert workflow.find_candidate(cid, "Иван").status == "already_paid"
    # Same user is not paid in the second collection.
    other_lookup = workflow.find_candidate(int(other.id), "Иван")
    assert other_lookup.status == "ok"
    assert other_lookup.candidate is not None
    assert other_lookup.candidate.user_id == 4


def test_confirm_rejects_when_fee_params_changed(db):
    services = build_services(db)
    cid, fee = _setup_services(services)
    workflow = services.guest_payments_workflow
    layout = "25.12.26 + 5 000,00 ₸ Пополнение Иван Петров\n"
    session = workflow.prepare_statement_pdf(
        cid, b"%PDF-1.4 fake", fee, parser=lambda _data: parse_statement_text(layout)
    )
    assert len(session.rows) == 1
    services.collections.update_collection(cid, fee_amount="6000")
    with pytest.raises(ServiceError) as excinfo:
        workflow.confirm_statement_row(
            cid, session.rows[0], session.fee, actor_id=1
        )
    assert excinfo.value.status_code == 409
    assert "изменились" in excinfo.value.detail
    assert services.guest_payments.count_active_payments(cid) == 0


def test_statement_charge_validation_and_not_participant(db):
    services = build_services(db)
    cid, _fee = _setup_services(services)
    workflow = services.guest_payments_workflow
    payments = services.guest_payments

    with pytest.raises(ServiceError) as wrong_currency:
        workflow.confirm_statement_charge(
            cid,
            user_id=4,
            amount_minor=500000,
            currency="USD",
            guests_covered=1,
            details=None,
            actor_id=1,
        )
    assert wrong_currency.value.status_code == 422
    with pytest.raises(ServiceError) as wrong_amount:
        workflow.confirm_statement_charge(
            cid,
            user_id=4,
            amount_minor=100000,
            currency="KZT",
            guests_covered=1,
            details=None,
            actor_id=1,
        )
    assert wrong_amount.value.status_code == 422
    with pytest.raises(ServiceError) as not_participant:
        workflow.confirm_statement_charge(
            cid,
            user_id=2,
            amount_minor=500000,
            currency="KZT",
            guests_covered=1,
            details=None,
            actor_id=1,
        )
    assert not_participant.value.status_code == 409
    assert "не участвует" in not_participant.value.detail

    result = workflow.confirm_statement_charge(
        cid,
        user_id=1,
        amount_minor=500000,
        currency="KZT",
        guests_covered=1,
        details=" details ",
        actor_id=7,
    )
    assert result.status == "created"
    payment = payments.get_active_for_user(cid, 1)
    assert payment is not None
    assert payment.payer_details == "details"
    assert payment.source == "pdf"
    assert payment.created_by == 7

    # Fee is re-read from the collection on confirmation.
    services.collections.update_collection(cid, fee_amount="6000")
    with pytest.raises(ServiceError):
        workflow.confirm_statement_charge(
            cid,
            user_id=4,
            amount_minor=500000,
            currency="KZT",
            guests_covered=1,
            details=None,
            actor_id=1,
        )
    fresh = workflow.confirm_statement_charge(
        cid,
        user_id=4,
        amount_minor=600000,
        currency="KZT",
        guests_covered=1,
        details=None,
        actor_id=1,
    )
    assert fresh.status == "created"
