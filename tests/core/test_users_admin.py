from __future__ import annotations

from core.context import build_services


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
