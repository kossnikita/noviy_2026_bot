from __future__ import annotations

import pytest

from core.context import build_services
from core.errors import ServiceError


def test_user_admin_helpers_and_register_promotion(db):
    services = build_services(db)
    users = services.users

    assert users.is_admin(1) is False
    assert users.list_admin_ids() == []

    assert (
        users.register_user(
            10, "first", "First", None, is_admin=True
        )
        == "registered"
    )
    assert (
        users.register_user(
            11, "second", "Second", None, is_admin=False
        )
        == "registered"
    )
    assert users.is_admin(10) is True
    assert users.is_admin(11) is False
    assert users.list_admin_ids() == [10]

    # Repeated /start with is_admin=True promotes an existing user.
    users.create_user(
        user_id=12,
        username="old",
        first_name="Old",
        last_name=None,
        is_admin=False,
        is_blacklisted=False,
    )
    assert (
        users.register_user(
            12, "old", "Old", None, is_admin=True
        )
        == "exists"
    )
    assert users.is_admin(12) is True
    assert users.list_admin_ids() == [10, 12]

    # Existing admins are not demoted by a regular /start.
    assert (
        users.register_user(
            10, "first", "First", None, is_admin=False
        )
        == "exists"
    )
    assert users.is_admin(10) is True
    assert users.is_admin(999) is False


def test_user_search_counts_managed_update_and_active_admin(db):
    services = build_services(db)
    users = services.users
    users.create_user(
        user_id=101,
        username="alice",
        first_name="Alice",
        last_name="Smith",
        is_admin=True,
        is_blacklisted=False,
    )
    users.create_user(
        user_id=102,
        username="bob_100",
        first_name="Bob",
        last_name=None,
        is_admin=False,
        is_blacklisted=True,
    )
    users.create_user(
        user_id=103,
        username=None,
        first_name="Алиса",
        last_name="Иванова",
        is_admin=False,
        is_blacklisted=False,
    )

    items, total = users.search_users("alice")
    assert total == 1
    assert [item.id for item in items] == [101]

    items, total = users.search_users("@ali")
    assert total == 1
    assert items[0].id == 101

    items, total = users.search_users("101")
    assert total == 1
    assert items[0].id == 101

    items, total = users.search_users("алиса")
    assert total == 1
    assert items[0].id == 103

    items, total = users.search_users("_")
    assert total == 1
    assert items[0].id == 102

    page, total = users.search_users("", limit=2, offset=1)
    assert total == 3
    assert [item.id for item in page] == [102, 103]

    counts = users.counts()
    assert counts.total == 3
    assert counts.admins == 1
    assert counts.banned == 1

    assert users.is_active_admin(101) is True
    updated = users.update_user_fields(
        102,
        first_name=None,
        username=None,
        actor_id=101,
    )
    assert updated.first_name is None
    assert updated.username is None

    with pytest.raises(ServiceError) as exc:
        users.update_user_fields(101, is_admin=False, actor_id=101)
    assert exc.value.status_code == 409
    with pytest.raises(ServiceError) as exc:
        users.update_user_fields(101, is_blacklisted=True, actor_id=101)
    assert exc.value.status_code == 409

    users.update_user_fields(101, is_blacklisted=True, actor_id=102)
    assert users.is_admin(101) is True
    assert users.is_active_admin(101) is False
