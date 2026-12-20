from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.schedulers.vouchers_sync import (
    process_voucher_deliveries,
    process_voucher_message_cleanup,
)
from core.context import build_services


def _bot():
    bot = AsyncMock()
    bot.send_photo = AsyncMock(
        return_value=SimpleNamespace(message_id=100)
    )
    bot.delete_message = AsyncMock(return_value=True)
    return bot


def _make_exhausted_voucher(services, *, user_id: int, total_games: int):
    v = services.vouchers.issue_voucher(user_id=user_id, total_games=total_games)
    for _ in range(total_games):
        services.vouchers.play_game(v.id)
    return v


@pytest.mark.asyncio
async def test_voucher_sync_sends_new_voucher_and_records_message(db):
    services = build_services(db)
    bot = _bot()

    v = services.vouchers.issue_voucher(user_id=555, total_games=3)
    processed = await process_voucher_deliveries(bot, services)
    assert processed == 1
    bot.send_photo.assert_awaited_once()
    assert bot.send_photo.await_args.kwargs["chat_id"] == 555
    assert str(v.code) in bot.send_photo.await_args.kwargs["caption"]
    markup = bot.send_photo.await_args.kwargs["reply_markup"]
    copy_button = markup.inline_keyboard[0][0]
    assert copy_button.text == "Скопировать код"
    assert copy_button.copy_text.text == str(v.code)

    messages = services.voucher_messages.list_messages(user_id=555)
    assert len(messages) == 1
    assert messages[0].message_id == 100
    assert messages[0].voucher_code == v.code

    job = services.outbox.get_by_dedup(f"voucher:{v.id}:555")
    assert job.status == "done"

    # A second pass does not duplicate the DM or the message record.
    processed2 = await process_voucher_deliveries(bot, services)
    assert processed2 == 0
    assert bot.send_photo.await_count == 1
    assert len(services.voucher_messages.list_messages(user_id=555)) == 1


@pytest.mark.asyncio
async def test_voucher_sync_marks_message_deleted_on_exhaustion(db):
    services = build_services(db)
    bot = _bot()

    v = _make_exhausted_voucher(services, user_id=888, total_games=2)
    services.voucher_messages.create_message(
        user_id=888, voucher_code=v.code, message_id=4000
    )

    processed = await process_voucher_message_cleanup(bot, services)
    assert processed == 1
    bot.delete_message.assert_awaited_once_with(
        chat_id=888, message_id=4000
    )
    active = services.voucher_messages.list_messages(user_id=888)
    assert active == []
    all_msgs = services.voucher_messages.list_messages(
        user_id=888, active_only=False
    )
    assert all_msgs[0].deleted_at is not None


@pytest.mark.asyncio
async def test_voucher_sync_skips_messages_not_exhausted(db):
    services = build_services(db)
    bot = _bot()

    v = services.vouchers.issue_voucher(user_id=777, total_games=5)
    services.vouchers.play_game(v.id)
    services.voucher_messages.create_message(
        user_id=777, voucher_code=v.code, message_id=4100
    )

    processed = await process_voucher_message_cleanup(bot, services)
    assert processed == 0
    bot.delete_message.assert_not_awaited()
    assert len(services.voucher_messages.list_messages(user_id=777)) == 1


@pytest.mark.asyncio
async def test_voucher_sync_temporary_deletion_error_keeps_active(db):
    services = build_services(db)
    bot = _bot()
    bot.delete_message = AsyncMock(side_effect=RuntimeError("network timeout"))

    v = _make_exhausted_voucher(services, user_id=999, total_games=1)
    services.voucher_messages.create_message(
        user_id=999, voucher_code=v.code, message_id=4200
    )

    processed = await process_voucher_message_cleanup(bot, services)
    assert processed == 1
    active = services.voucher_messages.list_messages(user_id=999)
    assert len(active) == 1
    assert active[0].deleted_at is None
    assert active[0].cleanup_attempts == 1
    assert active[0].last_cleanup_error and "network" in active[0].last_cleanup_error

    # Immediate second pass is skipped due to retry lease.
    processed2 = await process_voucher_message_cleanup(bot, services)
    assert processed2 == 0
    assert bot.delete_message.await_count == 1


@pytest.mark.asyncio
async def test_voucher_sync_not_found_counts_as_deleted(db):
    services = build_services(db)
    bot = _bot()
    bot.delete_message = AsyncMock(
        side_effect=RuntimeError("Bad Request: message to delete not found")
    )

    v = _make_exhausted_voucher(services, user_id=1001, total_games=1)
    services.voucher_messages.create_message(
        user_id=1001, voucher_code=v.code, message_id=4300
    )

    processed = await process_voucher_message_cleanup(bot, services)
    assert processed == 1
    all_msgs = services.voucher_messages.list_messages(
        user_id=1001, active_only=False
    )
    assert all_msgs[0].deleted_at is not None


@pytest.mark.asyncio
async def test_voucher_sync_deletes_message_when_voucher_missing(db):
    services = build_services(db)
    bot = _bot()

    services.voucher_messages.create_message(
        user_id=1002, voucher_code="9999", message_id=4400
    )

    processed = await process_voucher_message_cleanup(bot, services)
    assert processed == 1
    bot.delete_message.assert_awaited_once_with(
        chat_id=1002, message_id=4400
    )
    all_msgs = services.voucher_messages.list_messages(
        user_id=1002, active_only=False
    )
    assert all_msgs[0].deleted_at is not None
