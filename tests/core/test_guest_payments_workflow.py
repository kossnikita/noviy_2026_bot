from __future__ import annotations

from core.context import build_services
from core.services.guest_payments import (
    parse_fee_config,
    parse_statement_text,
)


def _setup_users(services):
    users = services.users
    users.create_user(
        user_id=1,
        username="admin",
        first_name="Админ",
        last_name=None,
        is_admin=True,
        is_blacklisted=False,
    )
    users.create_user(
        user_id=2,
        username="amir",
        first_name="Амир",
        last_name="Анасян",
        is_admin=False,
        is_blacklisted=False,
    )
    users.create_user(
        user_id=3,
        username="anna",
        first_name="Анна",
        last_name="Смирнова",
        is_admin=False,
        is_blacklisted=False,
    )
    users.create_user(
        user_id=4,
        username="ivan",
        first_name="Иван",
        last_name="Петров",
        is_admin=False,
        is_blacklisted=False,
    )


def test_workflow_review_statement_statuses_and_confirm(db):
    services = build_services(db)
    _setup_users(services)
    fee = parse_fee_config("5000", "KZT", "10")
    payments = services.guest_payments
    workflow = services.guest_payments_workflow

    # Анна уже оплатила ранее.
    payments.record_payment(
        user_id=3, amount_minor=500000, currency="KZT"
    )

    layout = """
25.12.26              + 5 000,00 ₸               Пополнение          Амир А.
25.12.26              + 10 000,00 ₸              Пополнение          Смирнова Анна
25.12.26              + 5 000,00 ₸               Пополнение          Несуществующий
25.12.26              + 262 600,00 ₸             Пополнение          PPWallet
- Сумма заблокирована. Банк ожидает подтверждения от платежной системы.
25.12.26              + 100,00 ₸                 Пополнение          Амир А.
25.12.26              + 5 000,00 $               Пополнение          Амир А.
"""
    session = workflow.review_statement(
        parse_statement_text(layout), fee
    )
    statuses = [outcome.status for outcome in session.outcomes]
    assert statuses == [
        "already_paid",
        "name_not_found",
        "blocked",
        "wrong_amount",
        "wrong_currency",
    ]
    assert len(session.rows) == 1
    row = session.rows[0]
    assert row.candidate.user_id == 2
    assert row.guests_covered == 1
    assert row.amount_minor == 500000
    assert session.outcomes[0].status == "already_paid"
    assert session.outcomes[0].candidate is not None
    assert session.outcomes[0].candidate.user_id == 3

    result = workflow.confirm_statement_row(
        row, fee, actor_id=999
    )
    assert result.status == "created"
    payment = payments.get_active_for_user(2)
    assert payment is not None
    assert payment.amount_minor == 500000
    assert payment.currency == "KZT"
    assert payment.source == "pdf"
    assert payment.guests_covered == 1
    assert payment.created_by == 999


def test_workflow_candidate_lookup_and_manual_confirm(db):
    services = build_services(db)
    _setup_users(services)
    fee = parse_fee_config("5000", "KZT", "10")
    payments = services.guest_payments
    workflow = services.guest_payments_workflow

    assert workflow.find_candidate("Никто").status == "not_found"
    # Админ исключается из кандидатов независимо от id.
    assert workflow.find_candidate("Админ").status == "not_found"

    lookup = workflow.find_candidate("Иван")
    assert lookup.status == "ok"
    assert lookup.candidate is not None
    assert lookup.candidate.user_id == 4

    result = workflow.confirm_manual_payment(
        "Иван", lookup.candidate, fee, actor_id=999
    )
    assert result.status == "created"
    payment = payments.get_active_for_user(4)
    assert payment is not None
    assert payment.source == "manual"
    assert payment.payer_details == "Иван"
    assert payment.amount_minor == 500000
    assert payment.currency == "KZT"
    assert payment.guests_covered == 1

    assert workflow.find_candidate("Иван").status == "already_paid"

    second = workflow.find_second_candidate("Иван", first_user_id=4)
    assert second.status == "same_as_first"
    assert second.candidate is not None
    assert second.candidate.user_id == 4

    second_paid = workflow.find_second_candidate("Иван", first_user_id=2)
    assert second_paid.status == "already_paid"

    second_ok = workflow.find_second_candidate("Амир", first_user_id=4)
    assert second_ok.status == "ok"
    assert second_ok.candidate is not None
    assert second_ok.candidate.user_id == 2

    page = workflow.list_paid_page(limit=10, offset=0)
    assert page.total == 1
    assert {item.payment.user_id for item in page.items} == {4}
    assert all(item.first_user is not None for item in page.items)
