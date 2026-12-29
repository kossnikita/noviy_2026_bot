from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from bot.config import Config
from bot.schedulers import guest_payment_reminders as reminders
from bot.schedulers.guest_payment_reminders import (
    REMINDER_MAX_CHARS,
    build_reminder_messages,
    maybe_schedule_due_reminders,
    parse_reminder_time,
    process_guest_payment_reminder_jobs,
    run_guest_payment_reminders,
)
from core.constants import (
    OutboxJobKind,
    OutboxJobStatus,
    SettingKey,
)
from core.context import build_services

NOW_UTC = datetime(2026, 1, 1, 7, 0, tzinfo=UTC)  # 10:00 Europe/Moscow
NOW_UTC_NEXT_DAY = datetime(2026, 1, 2, 7, 0, tzinfo=UTC)
TZ_NAME = "Europe/Moscow"
TARGET_TIME = "10:00"


def _user(
    user_id: int,
    *,
    first_name: str | None = "Name",
    last_name: str | None = None,
    username: str | None = None,
) -> Any:
    return SimpleNamespace(
        id=user_id,
        first_name=first_name,
        last_name=last_name,
        username=username,
    )


def _setup_users(services, count: int, *, start: int = 10, **kwargs) -> list[int]:
    ids: list[int] = []
    for index in range(count):
        user_id = start + index
        services.users.create_user(
            user_id=user_id,
            username=kwargs.get("username", f"u{user_id}"),
            first_name=kwargs.get("first_name", f"User {user_id}"),
            last_name=kwargs.get("last_name"),
            is_admin=False,
            is_blacklisted=False,
        )
        ids.append(user_id)
    return ids


def _setup_collection(
    services,
    user_ids=(),
    *,
    title: str = "Дом",
    reminders_enabled: bool = True,
):
    collection = services.collections.create_collection(
        title=title,
        fee_amount="5000",
        currency="KZT",
        tolerance_percent="10",
        reminders_enabled=reminders_enabled,
    )
    for uid in user_ids:
        services.collections.add_participant(int(collection.id), int(uid))
    return collection


def _setup_groups(services, chat_ids: list[int]) -> None:
    for chat_id in chat_ids:
        services.chats.upsert_chat(chat_id, "supergroup", f"Group {chat_id}")


class _ErrorBot:
    def __init__(self, error: Exception) -> None:
        self.error = error
        self.calls: list[tuple[int, str, dict[str, Any]]] = []

    async def send_message(self, chat_id: int, text: str, **kwargs: Any):
        self.calls.append((int(chat_id), text, kwargs))
        raise self.error


def test_parse_reminder_time():
    assert parse_reminder_time("10:00") == "10:00"
    assert parse_reminder_time("9:05") == "09:05"
    assert parse_reminder_time(" 09:05 ") == "09:05"
    assert parse_reminder_time("00:00") == "00:00"
    assert parse_reminder_time("23:59") == "23:59"
    for bad in ("", "24:00", "10:60", "abc", "10:5", "100:00", "10:00:00"):
        assert parse_reminder_time(bad) is None


def test_build_reminder_messages_empty():
    assert build_reminder_messages([], collection_title="Дом") == []
    assert build_reminder_messages([], collection_title="<Дом>") == []


def test_build_reminder_messages_links_labels_and_escaping():
    users = [
        _user(1, first_name="Анна", last_name="Иванова", username="anna"),
        _user(2, first_name=None, last_name=None, username="only_name"),
        _user(3, first_name=None, last_name=None, username=None),
        _user(
            4,
            first_name="<Evil & Co>",
            last_name="Test",
            username="evil",
        ),
    ]
    messages = build_reminder_messages(
        users, collection_title="<Дом & Co>"
    )
    assert len(messages) == 1
    text = messages[0]
    assert "Напоминание об оплате взноса" in text
    assert "Сбор: <b>&lt;Дом &amp; Co&gt;</b>" in text
    assert "Должников: <b>4</b>" in text
    assert "часть" not in text
    assert '<a href="tg://user?id=1">Анна Иванова</a>' in text
    assert '<a href="tg://user?id=2">@only_name</a>' in text
    assert '<a href="tg://user?id=3">id 3</a>' in text
    assert (
        '<a href="tg://user?id=4">&lt;Evil &amp; Co&gt; Test</a>' in text
    )
    for symbol in ("₸", "KZT", "взнос:"):
        assert symbol not in text.lower()


def test_build_reminder_messages_splits_by_max_users():
    users = [_user(i, first_name=f"User {i}") for i in range(1, 27)]
    messages = build_reminder_messages(users, collection_title="Дом")
    assert len(messages) == 2
    assert all("Сбор: <b>Дом</b>" in text for text in messages)
    assert "(часть 1/2)" in messages[0]
    assert "(часть 2/2)" in messages[1]
    assert messages[0].count('href="tg://user?id=') == 25
    assert messages[1].count('href="tg://user?id=') == 1
    assert "Должников: <b>26</b>" in messages[0]
    assert "Должников: <b>26</b>" in messages[1]


def test_build_reminder_messages_splits_by_chars():
    users = [
        _user(i, first_name="X" * 200) for i in range(1, 41)
    ]
    messages = build_reminder_messages(
        users, collection_title="Очень длинное название сбора " + "Y" * 60
    )
    assert len(messages) > 2
    assert all(len(text) <= REMINDER_MAX_CHARS for text in messages)
    assert sum(
        text.count('href="tg://user?id=') for text in messages
    ) == len(users)
    assert all('href="tg://user?id=' in text for text in messages)
    total_parts = len(messages)
    assert f"(часть 1/{total_parts})" in messages[0]
    assert f"(часть {total_parts}/{total_parts})" in messages[-1]
    assert all(
        "Сбор: <b>Очень длинное название сбора" in text
        for text in messages
    )


def test_maybe_schedule_only_at_matching_minute(db):
    services = build_services(db)
    ids = _setup_users(services, 2)
    _setup_collection(services, ids)
    _setup_groups(services, [-1001])

    wrong_time = datetime(2026, 1, 1, 7, 5, tzinfo=UTC)
    assert (
        maybe_schedule_due_reminders(
            services=services,
            now_utc=wrong_time,
            tz_name=TZ_NAME,
            target_time=TARGET_TIME,
        )
        == 0
    )
    assert services.settings.get(
        SettingKey.GUEST_PAYMENT_REMINDER_LAST_DATE
    ) is None

    created = maybe_schedule_due_reminders(
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
        target_time=TARGET_TIME,
    )
    assert created == 1
    assert services.settings.get(
        SettingKey.GUEST_PAYMENT_REMINDER_LAST_DATE
    ) == "2026-01-01"


def test_maybe_schedule_once_per_date_and_dedup(db):
    services = build_services(db)
    ids = _setup_users(services, 2)
    collection = _setup_collection(services, ids)
    cid = int(collection.id)
    _setup_groups(services, [-1001, -1002])

    created = maybe_schedule_due_reminders(
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
        target_time=TARGET_TIME,
    )
    assert created == 2

    repeated = maybe_schedule_due_reminders(
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
        target_time=TARGET_TIME,
    )
    assert repeated == 0

    # Simulate a lost setting: dedup keys still prevent duplicate jobs.
    services.settings.set(
        SettingKey.GUEST_PAYMENT_REMINDER_LAST_DATE, ""
    )
    replayed = maybe_schedule_due_reminders(
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
        target_time=TARGET_TIME,
    )
    assert replayed == 0

    dedup_key = f"guest_payment_reminder:2026-01-01:{cid}:-1001:1"
    job = services.outbox.get_by_dedup(dedup_key)
    assert job is not None
    assert job.kind == OutboxJobKind.GUEST_PAYMENT_REMINDER
    assert job.payload_json is not None
    assert f'"collection_id": {cid}' in job.payload_json

    next_day = maybe_schedule_due_reminders(
        services=services,
        now_utc=NOW_UTC_NEXT_DAY,
        tz_name=TZ_NAME,
        target_time=TARGET_TIME,
    )
    assert next_day == 2
    assert services.outbox.get_by_dedup(
        f"guest_payment_reminder:2026-01-02:{cid}:-1001:1"
    ) is not None


def test_maybe_schedule_multiple_parts_per_group(db):
    services = build_services(db)
    ids = _setup_users(services, 26)
    collection = _setup_collection(services, ids)
    cid = int(collection.id)
    _setup_groups(services, [-1001, -1002])

    created = maybe_schedule_due_reminders(
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
        target_time=TARGET_TIME,
    )
    assert created == 4
    first = services.outbox.get_by_dedup(
        f"guest_payment_reminder:2026-01-01:{cid}:-1001:1"
    )
    second = services.outbox.get_by_dedup(
        f"guest_payment_reminder:2026-01-01:{cid}:-1001:2"
    )
    assert first is not None and second is not None
    assert "(часть 1/2)" in first.payload_json
    assert "(часть 2/2)" in second.payload_json


def test_maybe_schedule_no_debtors_records_date(db):
    services = build_services(db)
    _setup_collection(services, [])
    _setup_groups(services, [-1001])

    created = maybe_schedule_due_reminders(
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
        target_time=TARGET_TIME,
    )
    assert created == 0
    assert services.settings.get(
        SettingKey.GUEST_PAYMENT_REMINDER_LAST_DATE
    ) == "2026-01-01"


def test_maybe_schedule_no_groups_records_date(db):
    services = build_services(db)
    ids = _setup_users(services, 2)
    _setup_collection(services, ids)

    created = maybe_schedule_due_reminders(
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
        target_time=TARGET_TIME,
    )
    assert created == 0
    assert services.settings.get(
        SettingKey.GUEST_PAYMENT_REMINDER_LAST_DATE
    ) == "2026-01-01"


def test_maybe_schedule_gate_without_enabled_collections(db):
    services = build_services(db)
    ids = _setup_users(services, 2)
    _setup_collection(services, ids, reminders_enabled=False)
    _setup_groups(services, [-1001])

    created = maybe_schedule_due_reminders(
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
        target_time=TARGET_TIME,
    )
    assert created == 0
    assert services.settings.get(
        SettingKey.GUEST_PAYMENT_REMINDER_LAST_DATE
    ) is None


def test_maybe_schedule_multiple_collections_separately(db):
    services = build_services(db)
    ids = _setup_users(services, 3)
    first = _setup_collection(services, ids[:2], title="Первый")
    second = _setup_collection(services, ids[1:], title="Второй")
    services.guest_payments.record_payment(
        int(first.id),
        user_id=ids[0],
        amount_minor=500000,
        currency="KZT",
    )
    _setup_groups(services, [-1001])

    created = maybe_schedule_due_reminders(
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
        target_time=TARGET_TIME,
    )
    assert created == 2
    first_job = services.outbox.get_by_dedup(
        f"guest_payment_reminder:2026-01-01:{int(first.id)}:-1001:1"
    )
    second_job = services.outbox.get_by_dedup(
        f"guest_payment_reminder:2026-01-01:{int(second.id)}:-1001:1"
    )
    assert first_job is not None and second_job is not None
    assert "Первый" in first_job.payload_json
    assert "Второй" in second_job.payload_json
    assert f'"collection_id": {int(first.id)}' in first_job.payload_json
    assert f'"collection_id": {int(second.id)}' in second_job.payload_json
    # First collection has one debtor (ids[1]); second has two (ids[1], ids[2]).
    assert "Должников: <b>1</b>" in first_job.payload_json
    assert "Должников: <b>2</b>" in second_job.payload_json


def test_maybe_schedule_enqueue_error_allows_retry(db, monkeypatch):
    services = build_services(db)
    ids = _setup_users(services, 2)
    _setup_collection(services, ids)
    _setup_groups(services, [-1001])

    def _boom(**_kwargs):
        raise RuntimeError("enqueue failed")

    with monkeypatch.context() as patch:
        patch.setattr(services.outbox, "enqueue", _boom)
        with pytest.raises(RuntimeError):
            maybe_schedule_due_reminders(
                services=services,
                    now_utc=NOW_UTC,
                tz_name=TZ_NAME,
                target_time=TARGET_TIME,
            )
    assert services.settings.get(
        SettingKey.GUEST_PAYMENT_REMINDER_LAST_DATE
    ) is None

    created = maybe_schedule_due_reminders(
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
        target_time=TARGET_TIME,
    )
    assert created == 1
    assert services.settings.get(
        SettingKey.GUEST_PAYMENT_REMINDER_LAST_DATE
    ) == "2026-01-01"


def _enqueue_job(
    services,
    *,
    dedup_key: str,
    payload: dict[str, Any],
) -> None:
    assert services.outbox.enqueue(
        kind=OutboxJobKind.GUEST_PAYMENT_REMINDER,
        dedup_key=dedup_key,
        payload=payload,
    )


@pytest.mark.asyncio
async def test_process_jobs_sends_html_and_completes(
    db, bot_and_session
):
    services = build_services(db)
    bot, session = bot_and_session
    _enqueue_job(
        services,
        dedup_key="reminder:1",
        payload={
            "chat_id": -1001,
            "text": "<b>hello</b>",
            "date": "2026-01-01",
            "part": 1,
            "parts": 1,
            "collection_id": 1,
        },
    )
    processed = await process_guest_payment_reminder_jobs(
        bot=bot,
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
    )
    assert processed == 1
    assert len(session.requests) == 1
    request = session.requests[0]
    assert request.api_method == "sendMessage"
    method = request.method
    assert int(method.chat_id) == -1001  # type: ignore[attr-defined]
    assert method.text == "<b>hello</b>"  # type: ignore[attr-defined]
    assert str(method.parse_mode).lower().endswith("html")  # type: ignore[attr-defined]
    job = services.outbox.get_by_dedup("reminder:1")
    assert job is not None
    assert job.status == OutboxJobStatus.DONE


@pytest.mark.asyncio
async def test_process_jobs_cancels_stale_date(db, bot_and_session):
    services = build_services(db)
    bot, session = bot_and_session
    _enqueue_job(
        services,
        dedup_key="reminder:stale",
        payload={
            "chat_id": -1001,
            "text": "old",
            "date": "2025-12-31",
            "part": 1,
            "parts": 1,
        },
    )
    processed = await process_guest_payment_reminder_jobs(
        bot=bot,
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
    )
    assert processed == 1
    assert session.requests == []
    job = services.outbox.get_by_dedup("reminder:stale")
    assert job is not None
    assert job.status == OutboxJobStatus.CANCELLED


@pytest.mark.asyncio
async def test_process_jobs_invalid_payload_goes_dead(db, bot_and_session):
    services = build_services(db)
    bot, session = bot_and_session
    _enqueue_job(services, dedup_key="reminder:bad", payload={})
    processed = await process_guest_payment_reminder_jobs(
        bot=bot,
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
    )
    assert processed == 1
    assert session.requests == []
    job = services.outbox.get_by_dedup("reminder:bad")
    assert job is not None
    assert job.status == OutboxJobStatus.DEAD


@pytest.mark.asyncio
async def test_process_jobs_permanent_error_goes_dead(db):
    services = build_services(db)
    _enqueue_job(
        services,
        dedup_key="reminder:permanent",
        payload={
            "chat_id": -1001,
            "text": "text",
            "date": "2026-01-01",
        },
    )
    bot = _ErrorBot(
        TelegramForbiddenError(method=None, message="bot was blocked")
    )
    processed = await process_guest_payment_reminder_jobs(
        bot=bot,  # type: ignore[arg-type]
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
    )
    assert processed == 1
    assert len(bot.calls) == 1
    job = services.outbox.get_by_dedup("reminder:permanent")
    assert job is not None
    assert job.status == OutboxJobStatus.DEAD


@pytest.mark.asyncio
async def test_process_jobs_temporary_error_is_retried(db):
    services = build_services(db)
    _enqueue_job(
        services,
        dedup_key="reminder:temporary",
        payload={
            "chat_id": -1001,
            "text": "text",
            "date": "2026-01-01",
        },
    )
    bot = _ErrorBot(
        TelegramBadRequest(method=None, message="Too Many Requests")
    )
    processed = await process_guest_payment_reminder_jobs(
        bot=bot,  # type: ignore[arg-type]
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
    )
    assert processed == 1
    assert len(bot.calls) == 1
    job = services.outbox.get_by_dedup("reminder:temporary")
    assert job is not None
    assert job.status == OutboxJobStatus.PENDING
    assert job.attempts == 1


@pytest.mark.asyncio
async def test_process_jobs_respects_pass_limit(
    db, bot_and_session, monkeypatch
):
    services = build_services(db)
    bot, session = bot_and_session
    monkeypatch.setattr(reminders, "REMINDER_MAX_JOBS_PER_PASS", 2)
    for index in range(3):
        _enqueue_job(
            services,
            dedup_key=f"reminder:limit:{index}",
            payload={
                "chat_id": -1001,
                "text": f"text {index}",
                "date": "2026-01-01",
            },
        )
    processed = await process_guest_payment_reminder_jobs(
        bot=bot,
        services=services,
        now_utc=NOW_UTC,
        tz_name=TZ_NAME,
    )
    assert processed == 2
    assert len(session.requests) == 2
    remaining = services.outbox.get_by_dedup("reminder:limit:2")
    assert remaining is not None
    assert remaining.status == OutboxJobStatus.PENDING


@pytest.mark.asyncio
@pytest.mark.parametrize("reminder_time", ["", "25:00"])
async def test_run_reminders_disabled_on_invalid_time(db, reminder_time):
    services = build_services(db)
    ids = _setup_users(services, 2)
    _setup_collection(services, ids)
    _setup_groups(services, [-1001])
    config = Config(
        bot_token="42:TEST",
        admin_id=999,
        guest_fee_reminder_time=reminder_time,
    )
    await run_guest_payment_reminders(
        bot=SimpleNamespace(),  # type: ignore[arg-type]
        services=services,
        config=config,
    )
    assert services.settings.get(
        SettingKey.GUEST_PAYMENT_REMINDER_LAST_DATE
    ) is None


def test_resolve_reminder_target_time_ignores_fee_env(monkeypatch):
    monkeypatch.setenv("GUEST_FEE_AMOUNT", "not-a-number")
    config = Config(
        bot_token="42:TEST",
        admin_id=999,
        guest_fee_reminder_time="10:00",
    )
    target, problem = reminders.resolve_reminder_target_time(config)
    assert target == "10:00"
    assert problem == ""
