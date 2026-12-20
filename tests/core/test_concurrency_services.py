from __future__ import annotations

import io
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from api.db_sa import Prize, PrizeWin
from core.context import build_services
from core.services import ServiceError


def test_register_and_blacklist_race_is_serialized(file_db):
    services = build_services(file_db)
    for i in range(8):
        username = f"race_user_{i}"
        user_id = 1000 + i
        barrier = threading.Barrier(2)
        errors: list[BaseException] = []

        def _register():
            barrier.wait()
            try:
                services.users.register_user(
                    user_id, username, "Race", None
                )
            except BaseException as e:  # pragma: no cover - diagnostic
                errors.append(e)

        def _blacklist():
            barrier.wait()
            try:
                services.blacklist.add_with_user_mark(username, "race")
            except BaseException as e:  # pragma: no cover - diagnostic
                errors.append(e)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_register)
            f2 = pool.submit(_blacklist)
            f1.result()
            f2.result()

        assert errors == []
        user = services.users.get(user_id)
        assert user is not None
        assert user.is_blacklisted is True


def test_profile_updates_do_not_overwrite_flags(file_db):
    services = build_services(file_db)
    services.users.create_user(
        user_id=77,
        username="admin",
        first_name="A",
        last_name=None,
        is_admin=True,
        is_blacklisted=True,
    )
    services.users.upsert_user(
        77, "admin2", "A2", "B", is_admin=False, is_blacklisted=False
    )
    services.users.update_profile(77, "admin3", "A3", "C")
    services.users.touch_activity(77)
    user = services.users.get(77)
    assert user.is_admin is True
    assert user.is_blacklisted is True
    assert user.username == "admin3"


def test_tracks_limit_and_duplicates_under_concurrency(file_db):
    services = build_services(file_db)
    services.settings.set_max_tracks_per_user(2)

    def _add(idx: int):
        return services.tracks.add_track_for_user(
            user_id=500,
            spotify_id=f"track_{idx}",
            name=f"T{idx}",
            artist="A",
            url=None,
        ).status

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(_add, range(8)))

    assert statuses.count("ok") == 2
    assert statuses.count("limit") == 6
    assert services.tracks.count_by_user(500) == 2

    services.settings.set_max_tracks_per_user(0)

    def _add_duplicate(_idx: int):
        return services.tracks.add_track_for_user(
            user_id=501,
            spotify_id="same_track",
            name="Same",
            artist="A",
            url=None,
        ).status

    with ThreadPoolExecutor(max_workers=8) as pool:
        dup_statuses = list(pool.map(_add_duplicate, range(8)))

    assert dup_statuses.count("ok") == 1
    assert dup_statuses.count("duplicate") == 7
    assert services.tracks.count_by_user(501) == 1


def test_voucher_play_is_atomic_under_concurrency(file_db):
    services = build_services(file_db)
    v = services.vouchers.issue_voucher(user_id=1, total_games=3)

    def _play(_idx: int):
        try:
            services.vouchers.play_game(v.id)
            return "ok"
        except ServiceError as e:
            return e.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_play, range(8)))

    assert results.count("ok") == 3
    assert results.count(400) == 5
    saved = services.vouchers.get_voucher(v.id)
    assert saved.use_count == 3
    assert saved.total_games == 3


def test_voucher_issue_concurrent_unique_codes(file_db):
    services = build_services(file_db)

    def _issue(i: int):
        return services.vouchers.issue_voucher(
            user_id=2000 + i, total_games=1
        ).code

    with ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(_issue, range(16)))

    assert len(set(codes)) == 16
    assert all(len(c) == 4 and c.isdigit() for c in codes)


def test_outbox_claim_lease_and_dedup(file_db):
    services = build_services(file_db)
    outbox = services.outbox
    assert outbox.enqueue(
        kind="test", dedup_key="dedup-1", payload={"a": 1}
    )
    assert not outbox.enqueue(
        kind="test", dedup_key="dedup-1", payload={"a": 2}
    )

    def _claim(_i: int):
        return outbox.claim_job(kinds=("test",), lease_s=30)

    with ThreadPoolExecutor(max_workers=4) as pool:
        claimed = list(pool.map(_claim, range(4)))

    got = [j for j in claimed if j is not None]
    assert len(got) == 1
    job = got[0]
    assert job.kind == "test"
    assert job.attempts == 1
    assert job.payload == {"a": 1}

    # Active lease prevents re-claim.
    assert outbox.claim_job(kinds=("test",)) is None

    # Expired lease can be reclaimed.
    future = (
        datetime.now(UTC).replace(tzinfo=None) + timedelta(seconds=120)
    )
    reclaimed = outbox.claim_job(kinds=("test",), now=future)
    assert reclaimed is not None
    assert reclaimed.id == job.id
    assert reclaimed.attempts == 2

    assert outbox.complete_job(job.id)
    assert outbox.claim_job(kinds=("test",), now=future + timedelta(days=1)) is None
    row = outbox.get_by_dedup("dedup-1")
    assert row.status == "done"


def test_voucher_cleanup_claim_is_exclusive(file_db):
    services = build_services(file_db)
    v = services.vouchers.issue_voucher(user_id=42, total_games=1)
    services.vouchers.play_game(v.id)
    services.voucher_messages.create_message(
        user_id=42, voucher_code=v.code, message_id=900
    )

    def _claim(_i: int):
        return services.voucher_messages.claim_next_cleanup(lease_s=30)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_claim, range(4)))

    claimed = [r for r in results if r is not None]
    assert len(claimed) == 1
    assert claimed[0].message_id == 900


def test_photo_same_name_concurrent_upload(file_db, tmp_path):
    services = build_services(file_db, photos_dir=tmp_path / "img")
    contents = [bytes([65 + i]) * 128 for i in range(6)]
    barrier = threading.Barrier(len(contents))

    def _upload(idx: int):
        barrier.wait()
        return services.photos.save_upload(
            "same.jpg", io.BytesIO(contents[idx]), added_by=idx + 1
        )

    with ThreadPoolExecutor(max_workers=len(contents)) as pool:
        rows = list(pool.map(_upload, range(len(contents))))

    assert len({r.id for r in rows}) == 1
    assert len(services.photos.list_photos()) == 1
    dst = tmp_path / "img" / "same.jpg"
    assert dst.exists()
    assert dst.read_bytes() in contents
    assert not list((tmp_path / "img").glob("*.tmp"))


def test_toggle_setting_under_concurrency(file_db):
    services = build_services(file_db)
    services.settings.set("allow_new_users", "1")

    def _toggle(_i: int):
        return services.settings.toggle_new_users()

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(_toggle, range(10)))

    assert results.count("0") == 5
    assert results.count("1") == 5
    assert services.settings.get("allow_new_users") == "1"


def test_create_wins_vs_delete_prize_keeps_fk_invariant(file_db):
    services = build_services(file_db)
    for i in range(6):
        name = f"prize_{i}"
        services.prizes.create_prize(name, f"Prize {i}")
        barrier = threading.Barrier(2)
        errors: list[BaseException] = []

        def _wins():
            barrier.wait()
            try:
                services.prizes.create_wins(
                    [{"user_id": 100 + i, "prize_name": name}]
                )
            except ServiceError as e:
                errors.append(e)

        def _delete():
            barrier.wait()
            try:
                services.prizes.delete_prize(name)
            except ServiceError as e:
                errors.append(e)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_wins)
            f2 = pool.submit(_delete)
            f1.result()
            f2.result()

        with file_db.session() as s:
            win_count = int(
                s.scalar(
                    select(func.count())
                    .select_from(PrizeWin)
                    .where(PrizeWin.prize_name == name)
                )
                or 0
            )
            prize_exists = (
                s.scalar(select(Prize.id).where(Prize.name == name)) is not None
            )
        assert not (win_count > 0 and not prize_exists)
        assert not (prize_exists and win_count == 0)
        for e in errors:
            assert isinstance(e, ServiceError)
            assert e.status_code in {404, 409}
