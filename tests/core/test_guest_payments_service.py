from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from core.context import build_services
from core.errors import ServiceError


def _create_user(services, user_id: int, *, is_admin: bool = False):
    if services.users.get(int(user_id)) is not None:
        return
    services.users.create_user(
        user_id=user_id,
        username=f"u{user_id}",
        first_name=f"User{user_id}",
        last_name=None,
        is_admin=is_admin,
        is_blacklisted=False,
    )


def _make_collection(
    services,
    user_ids=(),
    *,
    title: str = "Дом",
    amount: str = "5000",
    currency: str = "KZT",
    tolerance: str = "10",
    admin_ids=(),
    participant_ids: set[int] | None = None,
) -> int:
    all_ids = [int(v) for v in user_ids] + [int(v) for v in admin_ids]
    for uid in all_ids:
        _create_user(services, uid, is_admin=uid in set(admin_ids))
    collection = services.collections.create_collection(
        title=title,
        fee_amount=amount,
        currency=currency,
        tolerance_percent=tolerance,
    )
    members = set(all_ids) if participant_ids is None else set(participant_ids)
    for uid in sorted(members):
        if uid not in all_ids:
            _create_user(services, uid, is_admin=False)
        services.collections.add_participant(collection.id, uid)
    return int(collection.id)


def test_record_payment_creates_and_blocks_duplicate(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    cid = _make_collection(services, [10])
    first = payments.record_payment(
        cid,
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
    assert first.payment.collection_id == cid
    assert first.payment.user_id == 10
    assert first.payment.second_user_id is None
    assert first.payment.amount_minor == 500000
    assert first.payment.currency == "KZT"
    assert first.payment.guests_covered == 1
    assert first.payment.source == "manual"

    second = payments.record_payment(
        cid,
        user_id=10,
        amount_minor=500000,
        currency="KZT",
    )
    assert second.status == "already_paid"
    assert second.payment is not None
    assert second.payment.id == first.payment.id
    assert payments.count_active_payments(cid) == 1
    assert payments.has_paid(cid, 10) is True


def test_record_payment_requires_collection_and_participant(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    cid = _make_collection(services, [1])
    _create_user(services, 2)

    with pytest.raises(ServiceError) as excinfo:
        payments.record_payment(
            cid, user_id=2, amount_minor=500000, currency="KZT"
        )
    assert excinfo.value.status_code == 409
    assert "не участвует" in excinfo.value.detail
    assert payments.count_active_payments(cid) == 0

    with pytest.raises(ServiceError) as missing:
        payments.record_payment(
            999, user_id=1, amount_minor=500000, currency="KZT"
        )
    assert missing.value.status_code == 404


def test_payments_independent_across_collections(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    first = _make_collection(services, [1, 2], title="Первый")
    second = _make_collection(
        services, [1], title="Второй", currency="USD", amount="100"
    )

    first_payment = payments.record_payment(
        first, user_id=1, amount_minor=500000, currency="KZT"
    )
    second_payment = payments.record_payment(
        second, user_id=1, amount_minor=10000, currency="USD"
    )
    assert first_payment.status == "created"
    assert second_payment.status == "created"
    assert first_payment.payment is not None
    assert second_payment.payment is not None
    assert first_payment.payment.id != second_payment.payment.id
    assert payments.has_paid(first, 1)
    assert payments.has_paid(second, 1)
    assert payments.has_paid(first, 2) is False
    assert payments.count_active_payments(first) == 1
    assert payments.count_active_payments(second) == 1
    assert payments.summary(first).total_minor == 500000
    assert payments.summary(second).total_minor == 10000
    assert [u.id for u in payments.list_unpaid_users(first)] == [2]
    assert payments.list_unpaid_users(second) == []

    duplicate = payments.record_payment(
        first, user_id=1, amount_minor=500000, currency="KZT"
    )
    assert duplicate.status == "already_paid"


def test_active_payment_blocks_second_slot_and_cancel_frees(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    cid = _make_collection(services, [1, 2, 3])
    created = payments.record_payment(
        cid,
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
    assert payments.has_paid(cid, 1) is True
    assert payments.has_paid(cid, 2) is True

    duplicate = payments.record_payment(
        cid, user_id=2, amount_minor=500000, currency="KZT"
    )
    assert duplicate.status == "already_paid"
    duplicate_first = payments.record_payment(
        cid, user_id=3, amount_minor=500000, currency="KZT"
    )
    assert duplicate_first.status == "created"
    duplicate_second = payments.record_payment(
        cid, user_id=3, amount_minor=500000, currency="KZT"
    )
    assert duplicate_second.status == "already_paid"

    # Cancelling releases both participants.
    cancelled = payments.cancel_payment(payment.id, 999)
    assert cancelled is not None
    assert cancelled.cancelled_at is not None
    assert cancelled.cancelled_by == 999
    assert payments.has_paid(cid, 1) is False
    assert payments.has_paid(cid, 2) is False
    assert payments.cancel_payment(payment.id, 999) is None

    again = payments.record_payment(
        cid, user_id=2, amount_minor=500000, currency="KZT"
    )
    assert again.status == "created"


def test_attach_second_user_edge_cases(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    cid = _make_collection(
        services, [20, 21, 30, 31, 32, 40, 41, 42]
    )
    single = payments.record_payment(
        cid, user_id=20, amount_minor=500000, currency="KZT"
    ).payment
    assert payments.attach_second_user(single.id, 21).status == "not_group"

    group = payments.record_payment(
        cid,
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
        cid, user_id=40, amount_minor=500000, currency="KZT"
    )
    group2 = payments.record_payment(
        cid,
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


def test_attach_second_user_requires_participant(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    cid = _make_collection(services, [1, 2])
    _create_user(services, 3)
    group = payments.record_payment(
        cid,
        user_id=1,
        amount_minor=1000000,
        currency="KZT",
        guests_covered=2,
    ).payment
    result = payments.attach_second_user(group.id, 3)
    assert result.status == "not_participant"
    assert result.payment is not None
    assert result.payment.second_user_id is None


def test_summary_counts_unique_payers_totals_and_anonymous(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    cid = _make_collection(services, [1, 2, 3, 4, 5, 6])
    payments.record_payment(
        cid, user_id=1, amount_minor=500000, currency="KZT", guests_covered=1
    )
    group = payments.record_payment(
        cid,
        user_id=2,
        amount_minor=1000000,
        currency="KZT",
        guests_covered=2,
    ).payment
    payments.attach_second_user(group.id, 3)
    anonymous = payments.record_payment(
        cid,
        user_id=4,
        amount_minor=1000000,
        currency="KZT",
        guests_covered=2,
    ).payment
    payments.record_payment(
        cid, user_id=5, amount_minor=700, currency="USD", guests_covered=1
    )
    cancelled = payments.record_payment(
        cid,
        user_id=6,
        amount_minor=500000,
        currency="KZT",
        guests_covered=1,
    ).payment
    payments.cancel_payment(cancelled.id, 999)

    summary = payments.summary(cid)
    assert summary.unique_payers == 5
    assert summary.payments_count == 4
    assert summary.totals_minor == {
        "KZT": 500000 + 1000000 + 1000000,
        "USD": 700,
    }
    assert summary.totals == summary.totals_minor
    assert summary.total_minor == 2500700
    assert summary.anonymous_halves == 1
    assert anonymous is not None


def test_list_active_payments_order_and_pagination(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    cid = _make_collection(services, [1, 2, 3, 4, 5])
    ids = []
    for user_id in range(1, 6):
        row = payments.record_payment(
            cid, user_id=user_id, amount_minor=500000, currency="KZT"
        ).payment
        ids.append(row.id)
    assert payments.count_active_payments(cid) == 5
    first_page = payments.list_active_payments(cid, limit=2, offset=0)
    second_page = payments.list_active_payments(cid, limit=2, offset=2)
    assert [p.id for p in first_page] == sorted(ids, reverse=True)[:2]
    assert [p.id for p in second_page] == sorted(ids, reverse=True)[2:4]


def test_unpaid_users_include_admins_and_only_participants(file_db):
    services = build_services(file_db)
    cid = _make_collection(
        services,
        [2, 3, 4],
        admin_ids=[1],
    )
    # user 5 exists but is not a participant
    _create_user(services, 5)
    payments = services.guest_payments
    group = payments.record_payment(
        cid, user_id=2, amount_minor=1000000, currency="KZT", guests_covered=2
    ).payment
    payments.attach_second_user(group.id, 4)
    unpaid = payments.list_unpaid_users(cid)
    assert [u.id for u in unpaid] == [1, 3]
    assert payments.count_unpaid_users(cid) == 2
    assert payments.count_unpaid(cid) == 2
    assert [u.id for u in payments.list_all_unpaid_users(cid)] == [1, 3]


def test_list_all_unpaid_users_filters_and_order(file_db):
    services = build_services(file_db)
    cid = _make_collection(
        services, [2, 3, 4, 5, 6], admin_ids=[1]
    )
    payments = services.guest_payments
    payments.record_payment(
        cid, user_id=2, amount_minor=500000, currency="KZT"
    )
    group = payments.record_payment(
        cid,
        user_id=3,
        amount_minor=1000000,
        currency="KZT",
        guests_covered=2,
    ).payment
    payments.attach_second_user(group.id, 6)
    all_unpaid = payments.list_all_unpaid_users(cid)
    assert [u.id for u in all_unpaid] == [1, 4, 5]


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


def test_concurrent_record_attach_cancel_and_remove_are_serialized(
    file_db,
):
    services = build_services(file_db)
    payments = services.guest_payments
    cid = _make_collection(
        services, [500, 600, 601, 602, 603, 604, 605, 606, 607]
    )

    def _record(i: int) -> str:
        return payments.record_payment(
            cid, user_id=500, amount_minor=500000, currency="KZT"
        ).status

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(_record, range(8)))
    assert statuses.count("created") == 1
    assert statuses.count("already_paid") == 7

    group = payments.record_payment(
        cid,
        user_id=600,
        amount_minor=1000000,
        currency="KZT",
        guests_covered=2,
    ).payment
    assert group is not None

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

    # Removing a participant with an active payment is rejected.
    with pytest.raises(ServiceError) as excinfo:
        services.collections.remove_participant(cid, 500)
    assert excinfo.value.status_code == 409


def test_concurrent_record_and_remove_are_serialized(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    cid = _make_collection(services, [700])
    barrier = threading.Barrier(2)

    def _record():
        barrier.wait()
        try:
            status = payments.record_payment(
                cid, user_id=700, amount_minor=500000, currency="KZT"
            ).status
            return ("record", status)
        except ServiceError as exc:
            return ("record", exc.status_code)

    def _remove():
        barrier.wait()
        try:
            return ("remove", services.collections.remove_participant(cid, 700))
        except ServiceError as exc:
            return ("remove", exc.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        record_future = pool.submit(_record)
        remove_future = pool.submit(_remove)
        record_result = record_future.result()
        remove_result = remove_future.result()

    if remove_result == ("remove", True):
        assert record_result == ("record", 409)
        assert not services.collections.is_participant(cid, 700)
        assert payments.count_active_payments(cid) == 0
    else:
        assert remove_result == ("remove", 409)
        assert record_result == ("record", "created")
        assert services.collections.is_participant(cid, 700)
        assert payments.count_active_payments(cid) == 1


def test_service_validation(file_db):
    services = build_services(file_db)
    payments = services.guest_payments
    cid = _make_collection(services, [1])
    for bad in (
        dict(user_id=1, amount_minor=0, currency="KZT"),
        dict(user_id=1, amount_minor=10, currency="KZ"),
        dict(user_id=1, amount_minor=10, currency="KZT", guests_covered=3),
        dict(user_id=1, amount_minor=10, currency="KZT", source="other"),
    ):
        try:
            payments.record_payment(cid, **bad)
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 400
        else:  # pragma: no cover
            raise AssertionError(f"expected ServiceError for {bad}")
