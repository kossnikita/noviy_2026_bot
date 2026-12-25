from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from core.context import build_services


def test_record_payment_creates_and_blocks_duplicate(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    first = payments.record_payment(
        user_id=10,
        amount_minor=500000,
        currency="KZT",
        guests_covered=1,
        source="manual",
        payer_details="Amir",
        created_by=999,
    )
    assert first.status == "created"
    assert first.payment is not None
    assert first.payment.user_id == 10
    assert first.payment.second_user_id is None
    assert first.payment.amount_minor == 500000
    assert first.payment.currency == "KZT"
    assert first.payment.guests_covered == 1
    assert first.payment.source == "manual"

    second = payments.record_payment(
        user_id=10,
        amount_minor=500000,
        currency="KZT",
    )
    assert second.status == "already_paid"
    assert second.payment is not None
    assert second.payment.id == first.payment.id
    assert payments.count_active_payments() == 1
    assert payments.has_paid(10) is True


def test_active_payment_blocks_second_slot_and_cancel_frees(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    created = payments.record_payment(
        user_id=1,
        amount_minor=1000000,
        currency="KZT",
        guests_covered=2,
    )
    payment = created.payment
    assert payment is not None
    assert payment.second_user_id is None

    attached = payments.attach_second_user(payment.id, 2)
    assert attached.status == "attached"
    assert attached.payment is not None
    assert attached.payment.second_user_id == 2
    assert payments.has_paid(1) is True
    assert payments.has_paid(2) is True

    duplicate = payments.record_payment(
        user_id=2, amount_minor=500000, currency="KZT"
    )
    assert duplicate.status == "already_paid"
    duplicate_first = payments.record_payment(
        user_id=3, amount_minor=500000, currency="KZT"
    )
    assert duplicate_first.status == "created"
    duplicate_second = payments.record_payment(
        user_id=3, amount_minor=500000, currency="KZT"
    )
    assert duplicate_second.status == "already_paid"

    # Cancelling releases both participants.
    cancelled = payments.cancel_payment(payment.id, 999)
    assert cancelled is not None
    assert cancelled.cancelled_at is not None
    assert cancelled.cancelled_by == 999
    assert payments.has_paid(1) is False
    assert payments.has_paid(2) is False
    assert payments.cancel_payment(payment.id, 999) is None

    again = payments.record_payment(
        user_id=2, amount_minor=500000, currency="KZT"
    )
    assert again.status == "created"


def test_attach_second_user_edge_cases(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    single = payments.record_payment(
        user_id=20, amount_minor=500000, currency="KZT"
    ).payment
    assert payments.attach_second_user(single.id, 21).status == "not_group"

    group = payments.record_payment(
        user_id=30,
        amount_minor=1000000,
        currency="KZT",
        guests_covered=2,
    ).payment
    assert payments.attach_second_user(group.id, 30).status == "same_as_first"
    assert payments.attach_second_user(group.id, 31).status == "attached"
    assert (
        payments.attach_second_user(group.id, 31).status
        == "already_attached"
    )
    assert payments.attach_second_user(group.id, 32).status == "conflict"

    payments.record_payment(
        user_id=40, amount_minor=500000, currency="KZT"
    )
    group2 = payments.record_payment(
        user_id=41,
        amount_minor=1000000,
        currency="KZT",
        guests_covered=2,
    ).payment
    assert payments.attach_second_user(group2.id, 40).status == "already_paid"

    cancelled = payments.cancel_payment(group2.id, 999)
    assert cancelled is not None
    assert payments.attach_second_user(group2.id, 42).status == "cancelled"
    assert payments.attach_second_user(999999, 42).status == "not_found"


def test_summary_counts_unique_payers_totals_and_anonymous(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    payments.record_payment(
        user_id=1, amount_minor=500000, currency="KZT", guests_covered=1
    )
    group = payments.record_payment(
        user_id=2, amount_minor=1000000, currency="KZT", guests_covered=2
    ).payment
    payments.attach_second_user(group.id, 3)
    anonymous = payments.record_payment(
        user_id=4, amount_minor=1000000, currency="KZT", guests_covered=2
    ).payment
    payments.record_payment(
        user_id=5, amount_minor=700, currency="USD", guests_covered=1
    )
    cancelled = payments.record_payment(
        user_id=6, amount_minor=500000, currency="KZT", guests_covered=1
    ).payment
    payments.cancel_payment(cancelled.id, 999)

    summary = payments.summary()
    assert summary.unique_payers == 5
    assert summary.payments_count == 4
    assert summary.totals_minor == {"KZT": 500000 + 1000000 + 1000000, "USD": 700}
    assert summary.totals == summary.totals_minor
    assert summary.anonymous_halves == 1
    assert anonymous is not None


def test_list_active_payments_order_and_pagination(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    ids = []
    for user_id in range(1, 6):
        row = payments.record_payment(
            user_id=user_id, amount_minor=500000, currency="KZT"
        ).payment
        ids.append(row.id)
    assert payments.count_active_payments() == 5
    first_page = payments.list_active_payments(limit=2, offset=0)
    second_page = payments.list_active_payments(limit=2, offset=2)
    assert [p.id for p in first_page] == sorted(ids, reverse=True)[:2]
    assert [p.id for p in second_page] == sorted(ids, reverse=True)[2:4]


def test_unpaid_users_exclude_admins_and_paid(file_db):
    services = build_services(file_db)
    users = services.users
    users.create_user(
        user_id=1, username="admin", first_name="A", last_name=None,
        is_admin=True, is_blacklisted=False,
    )
    users.create_user(
        user_id=2, username="u2", first_name="B", last_name=None,
        is_admin=False, is_blacklisted=False,
    )
    users.create_user(
        user_id=3, username="u3", first_name="C", last_name=None,
        is_admin=False, is_blacklisted=True,
    )
    users.create_user(
        user_id=4, username="u4", first_name="D", last_name=None,
        is_admin=False, is_blacklisted=False,
    )
    payments = services.guest_payments
    group = payments.record_payment(
        user_id=2, amount_minor=1000000, currency="KZT", guests_covered=2
    ).payment
    payments.attach_second_user(group.id, 4)
    unpaid = payments.list_unpaid_users(999)
    assert [u.id for u in unpaid] == [3]
    assert payments.count_unpaid_users(999) == 1
    assert payments.count_unpaid(999) == 1
    # ADMIN_ID not present in users is still excluded naturally.
    assert [u.id for u in payments.list_unpaid_users(3)] == []
    assert payments.count_unpaid_users(3) == 0


def test_list_all_unpaid_users_filters_and_order(file_db):
    services = build_services(file_db)
    users = services.users
    users.create_user(
        user_id=1, username="admin", first_name="A", last_name=None,
        is_admin=True, is_blacklisted=False,
    )
    users.create_user(
        user_id=2, username="u2", first_name="B", last_name=None,
        is_admin=False, is_blacklisted=False,
    )
    users.create_user(
        user_id=3, username="u3", first_name="C", last_name=None,
        is_admin=False, is_blacklisted=False,
    )
    users.create_user(
        user_id=4, username="u4", first_name="D", last_name=None,
        is_admin=False, is_blacklisted=True,
    )
    users.create_user(
        user_id=5, username="u5", first_name="E", last_name=None,
        is_admin=False, is_blacklisted=False,
    )
    payments = services.guest_payments
    payments.record_payment(
        user_id=2, amount_minor=500000, currency="KZT"
    )
    group = payments.record_payment(
        user_id=3, amount_minor=1000000, currency="KZT", guests_covered=2
    ).payment
    payments.attach_second_user(group.id, 6)
    users.create_user(
        user_id=6, username="u6", first_name="F", last_name=None,
        is_admin=False, is_blacklisted=False,
    )
    all_unpaid = payments.list_all_unpaid_users(999)
    assert [u.id for u in all_unpaid] == [4, 5]
    assert [u.id for u in payments.list_all_unpaid_users(5)] == [4]
    # ADMIN_ID absent from users is excluded naturally.
    assert [
        u.id for u in payments.list_all_unpaid_users(777)
    ] == [u.id for u in all_unpaid]


def test_ui_message_tracking_attempts_and_cleanup(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    row = payments.track_ui_message(1, 100, 55, "menu")
    assert row.attempts == 0
    updated = payments.track_ui_message(1, 100, 55, "prompt")
    assert updated.id == row.id
    assert updated.kind == "prompt"
    assert len(payments.list_ui_messages(1)) == 1
    assert len(payments.list_ui_messages()) == 1
    assert payments.list_ui_messages(2) == []

    attempt1 = payments.mark_ui_message_attempt(100, 55, "timeout")
    assert attempt1 == 1
    rows = payments.list_ui_messages(1)
    assert rows[0].attempts == 1
    assert rows[0].last_error == "timeout"
    assert payments.mark_ui_message_attempt(100, 55, "timeout") == 2
    assert payments.mark_ui_message_attempt(100, 55, "timeout") is None
    assert payments.list_ui_messages(1) == []

    payments.track_ui_message(1, 100, 56, "menu")
    payments.track_ui_message(1, 100, 57, "notice")
    assert payments.forget_ui_message(100, 56) is True
    assert payments.forget_ui_message(100, 56) is False
    assert len(payments.list_ui_messages(1)) == 1
    assert payments.clear_ui_messages(1) == 1
    assert payments.list_ui_messages(1) == []


def test_concurrent_record_attach_cancel_are_serialized(file_db):
    services = build_services(file_db)
    payments = services.guest_payments

    def _record(i: int) -> str:
        return payments.record_payment(
            user_id=500, amount_minor=500000, currency="KZT"
        ).status

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(_record, range(8)))
    assert statuses.count("created") == 1
    assert statuses.count("already_paid") == 7

    group = payments.record_payment(
        user_id=600, amount_minor=1000000, currency="KZT", guests_covered=2
    ).payment

    def _attach(i: int) -> str:
        return payments.attach_second_user(group.id, 601 + i).status

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_attach, range(6)))
    assert results.count("attached") == 1
    assert all(
        r in {"attached", "conflict", "already_attached"} for r in results
    )

    def _cancel(_i: int):
        return payments.cancel_payment(group.id, 999) is not None

    with ThreadPoolExecutor(max_workers=6) as pool:
        cancelled = list(pool.map(_cancel, range(6)))
    assert cancelled.count(True) == 1
    assert cancelled.count(False) == 5


def test_service_validation(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    for bad in (
        dict(user_id=1, amount_minor=0, currency="KZT"),
        dict(user_id=1, amount_minor=10, currency="KZ"),
        dict(user_id=1, amount_minor=10, currency="KZT", guests_covered=3),
        dict(user_id=1, amount_minor=10, currency="KZT", source="other"),
    ):
        try:
            payments.record_payment(**bad)
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 400
        else:  # pragma: no cover
            raise AssertionError(f"expected ServiceError for {bad}")
