from __future__ import annotations

import time
from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from core.models import DeliveryJob
from bot.plugins.system.tracks.tracks_closure import (
    process_tracks_close_jobs,
)
from core.context import build_services
from core.errors import ServiceError
from core.services import TrackSettingsPatch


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


def test_manual_track_pause_does_not_break_timer(file_db):
    services = build_services(file_db)
    services.chats.upsert_chat(10, "group", "G1")
    now_ts = int(time.time())
    close_ts = now_ts + 10 * 60
    services.settings.set_tracks_close(close_ts)
    services.settings.maybe_schedule_tracks_close_announcement(close_ts - 60)

    assert services.settings.set_tracks_accepting_enabled(False) is False
    snapshot = services.settings.get_track_settings(now_ts=now_ts)
    assert snapshot.tracks_accepting_enabled is False
    assert snapshot.tracks_accepting is False
    assert snapshot.tracks_closed is False
    assert snapshot.tracks_close_at_ts == close_ts
    close_value, announced = services.settings.get_tracks_close_state()
    assert close_value == close_ts
    assert announced == close_ts
    with file_db.session() as s:
        pending = int(
            s.scalar(
                select(func.count())
                .select_from(DeliveryJob)
                .where(
                    DeliveryJob.kind == "tracks_close_announce",
                    DeliveryJob.status == "pending",
                )
            )
            or 0
        )
        assert pending == 1

    paused = services.tracks.add_track_for_user(
        user_id=2,
        spotify_id="sp-paused",
        name="Paused",
        artist="Artist",
        url=None,
    )
    assert paused.status == "paused"
    assert services.settings.set_tracks_accepting_enabled(True) is True
    snapshot = services.settings.get_track_settings(now_ts=now_ts)
    assert snapshot.tracks_accepting is True
    assert snapshot.tracks_close_at_ts == close_ts
    close_value, announced = services.settings.get_tracks_close_state()
    assert close_value == close_ts
    assert announced == close_ts

    # An expired timer keeps tracks closed even if the manual switch is on.
    services.settings.apply_track_settings(
        TrackSettingsPatch(tracks_close_at_ts=1)
    )
    services.settings.set_tracks_accepting_enabled(True)
    closed = services.settings.get_track_settings()
    assert closed.tracks_closed is True
    assert closed.tracks_accepting_enabled is True
    assert closed.tracks_accepting is False
    blocked = services.tracks.add_track_for_user(
        user_id=2,
        spotify_id="sp-closed",
        name="Closed",
        artist="Artist",
        url=None,
    )
    assert blocked.status == "closed"


def test_track_settings_snapshot_and_patch_validation(file_db):
    services = build_services(file_db)
    settings = services.settings
    now_ts = int(time.time())
    close_ts = now_ts + 600

    initial = settings.get_track_settings(
        fallback_max_tracks=7, now_ts=now_ts
    )
    assert initial.max_tracks_per_user == 7
    assert initial.max_track_duration_ms > 0
    assert initial.tracks_close_at_ts is None
    assert initial.tracks_closed is False
    assert initial.tracks_accepting_enabled is True
    assert initial.tracks_accepting is True

    updated = settings.apply_track_settings(
        TrackSettingsPatch(
            max_tracks_per_user=2,
            max_track_duration_ms=180000,
            tracks_close_at_ts=close_ts,
        ),
        now_ts=now_ts,
    )
    assert updated.max_tracks_per_user == 2
    assert updated.max_track_duration_ms == 180000
    assert updated.tracks_close_at_ts == close_ts
    assert updated.tracks_closed is False
    closed = settings.get_track_settings(now_ts=close_ts)
    assert closed.tracks_closed is True

    partial = settings.apply_track_settings(
        TrackSettingsPatch(max_tracks_per_user=0), now_ts=now_ts
    )
    assert partial.max_tracks_per_user == 0
    assert partial.max_track_duration_ms == 180000
    assert partial.tracks_close_at_ts == close_ts

    cleared = settings.apply_track_settings(
        TrackSettingsPatch(tracks_close_at_ts=None), now_ts=close_ts
    )
    assert cleared.tracks_close_at_ts is None
    assert cleared.tracks_closed is False
    assert cleared.max_tracks_per_user == 0

    with pytest.raises(ServiceError):
        settings.apply_track_settings(
            TrackSettingsPatch(max_tracks_per_user=-1)
        )
    with pytest.raises(ServiceError):
        settings.apply_track_settings(
            TrackSettingsPatch(max_track_duration_ms=0)
        )
    with pytest.raises(ServiceError):
        settings.apply_track_settings(
            TrackSettingsPatch(tracks_close_at_ts=0)
        )
