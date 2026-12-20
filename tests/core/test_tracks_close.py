from __future__ import annotations

import time
from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from api.db_sa import DeliveryJob
from bot.plugins.system.tracks.tracks_closure import (
    process_tracks_close_jobs,
)
from core.context import build_services


def test_tracks_close_schedule_window_and_cancel_stale_jobs(file_db):
    services = build_services(file_db)
    services.chats.upsert_chat(10, "group", "G1")
    services.chats.upsert_chat(20, "supergroup", "G2")

    now_ts = int(time.time())
    close_ts = now_ts + 20 * 60
    services.settings.set_tracks_close(close_ts)

    # Outside the 15-minute window: nothing scheduled.
    assert services.settings.maybe_schedule_tracks_close_announcement(
        now_ts
    ) == 0

    # Entering the window creates one job per group and records announced_for.
    created = services.settings.maybe_schedule_tracks_close_announcement(
        close_ts - 5 * 60
    )
    assert created == 2
    assert (
        services.settings.maybe_schedule_tracks_close_announcement(
            close_ts - 4 * 60
        )
        == 0
    )
    close_value, announced = services.settings.get_tracks_close_state()
    assert close_value == close_ts
    assert announced == close_ts

    with file_db.session() as s:
        jobs = list(
            s.scalars(
                select(DeliveryJob).where(
                    DeliveryJob.kind == "tracks_close_announce"
                )
            )
        )
        assert len(jobs) == 2
        assert all(j.status == "pending" for j in jobs)

    # Changing the time cancels old jobs and resets announced_for.
    new_close_ts = close_ts + 3600
    services.settings.set_tracks_close(new_close_ts)
    with file_db.session() as s:
        statuses = list(
            s.scalars(
                select(DeliveryJob.status).where(
                    DeliveryJob.kind == "tracks_close_announce"
                )
            )
        )
        assert statuses == ["cancelled", "cancelled"]
    close_value, announced = services.settings.get_tracks_close_state()
    assert close_value == new_close_ts
    assert announced == 0

    # Disabling cancels jobs too.
    services.settings.set_tracks_close(new_close_ts - 2 * 60)
    services.settings.set_tracks_close(new_close_ts - 60)
    assert services.settings.get_tracks_close_ts() == new_close_ts - 60
    assert services.settings.maybe_schedule_tracks_close_announcement(
        new_close_ts - 120
    ) == 2
    services.settings.set_tracks_close(None)
    assert services.settings.get_tracks_close_ts() is None
    with file_db.session() as s:
        active = int(
            s.scalar(
                select(func.count())
                .select_from(DeliveryJob)
                .where(
                    DeliveryJob.kind == "tracks_close_announce",
                    DeliveryJob.status.in_(["pending", "processing"]),
                )
            )
            or 0
        )
        assert active == 0


@pytest.mark.asyncio
async def test_tracks_close_worker_sends_and_cancels_stale_jobs(file_db):
    services = build_services(file_db)
    services.chats.upsert_chat(10, "group", "G1")
    now_ts = int(time.time())
    close_ts = now_ts + 5 * 60
    services.settings.set_tracks_close(close_ts)
    services.settings.maybe_schedule_tracks_close_announcement(close_ts - 60)

    sent: list[tuple[int, str]] = []

    class FakeBot:
        async def send_message(self, chat_id, text):
            sent.append((chat_id, text))
            return True

    assert await process_tracks_close_jobs(FakeBot(), services) == 1
    assert len(sent) == 1
    assert sent[0][0] == 10
    assert "через 15 минут" in sent[0][1]

    # Stale job for an old close_ts is cancelled without sending.
    services.settings.set_tracks_close(close_ts + 100)
    services.settings.maybe_schedule_tracks_close_announcement(close_ts - 60)
    # Schedule for the new close_ts as well, then artificially insert old
    # pending job row to verify worker stale check.
    services.settings.set_tracks_close(close_ts)
    services.settings.maybe_schedule_tracks_close_announcement(close_ts - 60)
    services.settings.set_tracks_close(close_ts + 100)
    with file_db.session() as s:
        s.add(
            DeliveryJob(
                kind="tracks_close_announce",
                dedup_key="manual-stale",
                payload_json=(
                    '{"close_ts": %d, "chat_id": 10}' % close_ts
                ),
                status="pending",
                attempts=0,
                available_at=datetime.now(timezone.utc).replace(tzinfo=None),
                updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        s.commit()

    before = len(sent)
    await process_tracks_close_jobs(FakeBot(), services)
    assert len(sent) >= before  # new close_ts jobs may be sent; stale isn't
    stale = services.outbox.get_by_dedup("manual-stale")
    assert stale is not None
    assert stale.status == "cancelled"
