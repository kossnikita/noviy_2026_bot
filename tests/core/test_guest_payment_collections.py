from __future__ import annotations

from decimal import Decimal

import pytest

from core.context import build_services
from core.errors import ServiceError
from core.services.guest_payments import FeeConfigError
from core.services.guest_payments.fee import FeeConfig


def _user(services, uid: int, *, first_name: str = "User", username=None):
    services.users.create_user(
        user_id=uid,
        username=username or f"u{uid}",
        first_name=first_name,
        last_name=None,
        is_admin=False,
        is_blacklisted=False,
    )


def _collection(services, **overrides):
    params = dict(
        title="Дом",
        fee_amount="5000",
        currency="KZT",
        tolerance_percent="10",
    )
    params.update(overrides)
    return services.collections.create_collection(**params)


def test_fee_config_validation_and_currency_normalization(db):
    services = build_services(db)
    collections = services.collections

    with pytest.raises(FeeConfigError):
        FeeConfig.from_minor(500000, "ABC", "10")
    with pytest.raises(ServiceError) as bad_currency:
        _collection(services, currency="ABC")
    assert bad_currency.value.status_code == 422
    with pytest.raises(ServiceError):
        _collection(services, currency="US")
    with pytest.raises(ServiceError):
        _collection(services, fee_amount="0")
    with pytest.raises(ServiceError):
        _collection(services, fee_amount="-10")
    with pytest.raises(ServiceError):
        _collection(services, fee_amount="abc")
    with pytest.raises(ServiceError):
        _collection(services, tolerance_percent="50")
    with pytest.raises(ServiceError):
        _collection(services, tolerance_percent="-1")
    with pytest.raises(ServiceError):
        _collection(services, title="   ")
    with pytest.raises(ServiceError):
        _collection(services, title="x" * 129)

    created = _collection(
        services,
        title="  Поездка  ",
        fee_amount="5 000,50",
        currency="usd",
        tolerance_percent="12,5%",
    )
    assert created.title == "Поездка"
    assert created.fee_amount_minor == 500050
    assert created.currency == "USD"
    assert created.reminders_enabled is False
    fee = collections.get_fee_config(created.id)
    assert fee.amount_minor == 500050
    assert fee.currency_code == "USD"
    assert fee.tolerance_percent == Decimal("12.5")


def test_update_collection_and_currency_immutability(db):
    services = build_services(db)
    collections = services.collections
    created = _collection(services)
    before = created.updated_at

    updated = collections.update_collection(
        created.id,
        title="  Дом 2 ",
        fee_amount="7000",
        tolerance_percent="15",
        reminders_enabled=True,
    )
    assert updated.title == "Дом 2"
    assert updated.fee_amount_minor == 700000
    assert updated.tolerance_percent == Decimal("15")
    assert updated.reminders_enabled is True
    assert updated.updated_at >= before
    assert updated.currency == "KZT"

    same_currency = collections.update_collection(
        created.id, currency="kzt"
    )
    assert same_currency.currency == "KZT"
    with pytest.raises(ServiceError) as excinfo:
        collections.update_collection(created.id, currency="USD")
    assert excinfo.value.status_code == 422

    with pytest.raises(ServiceError):
        collections.update_collection(created.id, title=" ")
    with pytest.raises(ServiceError):
        collections.update_collection(created.id, fee_amount="0")
    with pytest.raises(ServiceError):
        collections.update_collection(created.id, tolerance_percent="50")
    with pytest.raises(ServiceError) as missing:
        collections.update_collection(999, title="X")
    assert missing.value.status_code == 404


def test_collection_not_found_and_invalid_runtime_currency(db):
    services = build_services(db)
    collections = services.collections
    with pytest.raises(ServiceError) as excinfo:
        collections.get_fee_config(999)
    assert excinfo.value.status_code == 404

    # Simulate a bad currency that slipped past migration format validation.
    from core.models import PaymentCollection

    services.db.run_tx(
        lambda s: s.add(
            PaymentCollection(
                title="Bad",
                fee_amount_minor=100000,
                currency="ABC",
                tolerance_percent=10,
                reminders_enabled=False,
            )
        )
    )
    bad = next(
        item.collection
        for item in collections.list_collections()
        if item.collection.title == "Bad"
    )
    with pytest.raises(ServiceError) as bad_currency:
        collections.get_fee_config(bad.id)
    assert bad_currency.value.status_code == 422
    assert "Сбор настроен некорректно" in bad_currency.value.detail


def test_participants_add_remove_idempotent_and_validation(db):
    services = build_services(db)
    collections = services.collections
    cid = int(_collection(services).id)
    _user(services, 1)
    _user(services, 2)

    assert collections.add_participant(cid, 1) is True
    assert collections.add_participant(cid, 1) is False
    assert collections.is_participant(cid, 1) is True
    assert collections.list_participant_ids(cid) == [1]
    assert [u.id for u in collections.list_participants(cid)] == [1]

    assert collections.remove_participant(cid, 1) is True
    assert collections.remove_participant(cid, 1) is False
    assert collections.is_participant(cid, 1) is False

    with pytest.raises(ServiceError) as missing_user:
        collections.add_participant(cid, 999)
    assert missing_user.value.status_code == 404
    with pytest.raises(ServiceError) as missing_collection:
        collections.add_participant(999, 1)
    assert missing_collection.value.status_code == 404
    with pytest.raises(ServiceError) as remove_missing:
        collections.remove_participant(999, 1)
    assert remove_missing.value.status_code == 404


def test_set_participation_toggle_and_active_payment_guard(db):
    services = build_services(db)
    collections = services.collections
    payments = services.guest_payments
    cid = int(_collection(services).id)
    for uid in (1, 2, 3):
        _user(services, uid)

    assert collections.set_participation(1, cid, True) is True
    assert collections.set_participation(1, cid, True) is True
    assert collections.is_participant(cid, 1)
    assert collections.set_participation(1, cid, False) is False
    assert collections.is_participant(cid, 1) is False

    collections.add_participant(cid, 2)
    collections.add_participant(cid, 3)
    group = payments.record_payment(
        cid,
        user_id=2,
        amount_minor=1000000,
        currency="KZT",
        guests_covered=2,
    ).payment
    payments.attach_second_user(group.id, 3)

    for uid in (2, 3):
        with pytest.raises(ServiceError) as excinfo:
            collections.remove_participant(cid, uid)
        assert excinfo.value.status_code == 409
        assert excinfo.value.detail == "Участник уже оплатил сбор"
        with pytest.raises(ServiceError) as excinfo2:
            collections.set_participation(uid, cid, False)
        assert excinfo2.value.status_code == 409

    payments.cancel_payment(group.id, 999)
    assert collections.remove_participant(cid, 2) is True
    assert collections.remove_participant(cid, 3) is True


def test_copy_participants_idempotent_and_errors(db):
    services = build_services(db)
    collections = services.collections
    source = int(_collection(services, title="Src").id)
    target = int(_collection(services, title="Dst").id)
    for uid in (1, 2, 3):
        _user(services, uid)
    collections.add_participant(source, 1)
    collections.add_participant(source, 2)
    collections.add_participant(target, 2)
    collections.add_participant(target, 3)

    assert collections.copy_participants(target, source) == 1
    assert collections.list_participant_ids(target) == [1, 2, 3]
    assert collections.copy_participants(target, source) == 0
    assert collections.list_participant_ids(source) == [1, 2]

    with pytest.raises(ServiceError) as same:
        collections.copy_participants(target, target)
    assert same.value.status_code == 422
    assert (
        same.value.detail
        == "Нельзя копировать участников из того же сбора"
    )
    with pytest.raises(ServiceError) as missing:
        collections.copy_participants(target, 999)
    assert missing.value.status_code == 404


def test_list_collections_aggregate_counts(db):
    services = build_services(db)
    collections = services.collections
    payments = services.guest_payments
    for uid in (1, 2, 3, 4, 5):
        _user(services, uid)
    first = int(_collection(services, title="Первый").id)
    second = int(
        _collection(
            services, title="Второй", currency="USD", fee_amount="100"
        ).id
    )
    for uid in (1, 2, 3, 4):
        collections.add_participant(first, uid)
    for uid in (1, 5):
        collections.add_participant(second, uid)

    payments.record_payment(
        first, user_id=1, amount_minor=500000, currency="KZT"
    )
    group = payments.record_payment(
        first,
        user_id=2,
        amount_minor=1000000,
        currency="KZT",
        guests_covered=2,
    ).payment
    payments.attach_second_user(group.id, 3)
    payments.record_payment(
        second, user_id=5, amount_minor=10000, currency="USD"
    )

    stats = {item.collection.id: item for item in collections.list_collections()}
    first_stats = stats[first]
    assert first_stats.participants_count == 4
    assert first_stats.paid_count == 3
    assert first_stats.unpaid_count == 1
    assert first_stats.total_minor == 1500000
    assert first_stats.payments_count == 2
    second_stats = stats[second]
    assert second_stats.participants_count == 2
    assert second_stats.paid_count == 1
    assert second_stats.unpaid_count == 1
    assert second_stats.total_minor == 10000
    assert second_stats.payments_count == 1

    single = collections.collection_stats(first)
    assert single.total_minor == 1500000
    assert isinstance(single.total_minor, int)
    assert single.unpaid_count == 1

    reminder_enabled = collections.update_collection(
        first, reminders_enabled=True
    )
    assert reminder_enabled.id == first
    assert [item.id for item in collections.list_reminder_collections()] == [
        first
    ]


def test_list_for_user_and_search_participants(db):
    services = build_services(db)
    collections = services.collections
    payments = services.guest_payments
    first = int(_collection(services, title="Первый").id)
    second = int(_collection(services, title="Второй").id)
    _user(services, 1, first_name="Амир", username="amir")
    _user(services, 2, first_name="Анна", username="anna")
    _user(services, 3, first_name="Иван", username="ivan")
    collections.add_participant(first, 1)
    collections.add_participant(first, 2)
    collections.add_participant(second, 1)
    payments.record_payment(
        first, user_id=1, amount_minor=500000, currency="KZT"
    )

    states = collections.list_for_user(1)
    assert [(s.collection.id, s.participates) for s in states] == [
        (first, True),
        (second, True),
    ]
    states2 = collections.list_for_user(3)
    assert [(s.collection.id, s.participates) for s in states2] == [
        (first, False),
        (second, False),
    ]
    with pytest.raises(ServiceError) as missing:
        collections.list_for_user(999)
    assert missing.value.status_code == 404

    items, total = collections.search_participants(first, query="")
    assert total == 2
    assert [(item.user.id, item.paid) for item in items] == [
        (1, True),
        (2, False),
    ]
    items, total = collections.search_participants(first, query="анна")
    assert total == 1
    assert items[0].user.id == 2
    items, total = collections.search_participants(first, query="1")
    assert total == 1
    assert items[0].user.id == 1
    page, total = collections.search_participants(
        first, query="", limit=1, offset=1
    )
    assert total == 2
    assert [item.user.id for item in page] == [2]
    with pytest.raises(ServiceError) as missing_collection:
        collections.search_participants(999)
    assert missing_collection.value.status_code == 404
