from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

from core.constants import LockKey, OutboxJobKind
from core.context import build_services
from core.media_processing import ProcessedMedia
from core.services import MediaImportItem, build_td_message
from core.services.common import utcnow
from core.storage import LocalStorage


class _FakeProcessor:
    def process(self, input_path: Path, media_type: str, output_dir: Path):
        ext = "jpg" if media_type == "photo" else "mp4"
        data = b"processed:" + Path(input_path).name.encode()
        out = Path(output_dir) / f"out.{ext}"
        out.write_bytes(data)
        return ProcessedMedia(
            path=out,
            media_type=media_type,
            mime_type="image/jpeg" if media_type == "photo" else "video/mp4",
            extension=ext,
            width=800,
            height=600,
            duration=None if media_type == "photo" else 5.0,
            source_duration=None,
            fps=None if media_type == "photo" else 30,
            file_size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )


def _setup(file_db, tmp_path, *, base="https://party.example"):
    local_dir = tmp_path / "telegram-bot-api"
    img_dir = tmp_path / "img"
    services = build_services(
        file_db,
        storage=LocalStorage(img_dir, public_base_url=base),
        processor=_FakeProcessor(),
        local_data_dir=local_dir,
    )
    return services, local_dir, img_dir


def _import_photo(
    services,
    local_dir: Path,
    *,
    unique: str,
    chat_id: int = -100,
    message_id: int = 1,
    added_by: int = 123,
    author_name: str = "Саня",
    author_username: str | None = "sanya",
    caption: str | None = None,
    media_type: str = "photo",
):
    path = local_dir / "media" / f"{unique}.{ 'jpg' if media_type == 'photo' else 'mp4'}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"raw")
    result = services.photos.import_media(
        [
            MediaImportItem(
                file_path=str(path),
                file_unique_id=unique,
                media_type=media_type,
                chat_id=chat_id,
                message_id=message_id,
                caption=caption,
                author_name=author_name,
                author_username=author_username,
                message_date=datetime(
                    2026, 12, 31, 20, 41, 1, tzinfo=UTC
                ),
            )
        ],
        added_by=added_by,
    )[0]
    assert result.created is True, result.error
    return result.photo


def test_command_events_have_seq_ids_and_persist(file_db, tmp_path):
    services, _local, _img = _setup(file_db, tmp_path)
    author = {"tg_id": 5, "name": "Саня", "username": "sanya"}
    first = services.td.emit_command("boom", {}, author)
    second = services.td.emit_command("heads", {"person": "Саня"}, author)
    assert first["v"] == 1
    assert first["type"] == "command"
    assert first["seq"] == 1
    assert second["seq"] == 2
    assert first["data"]["id"].startswith("c_")
    assert second["data"]["id"].startswith("c_")
    assert first["data"]["id"] != second["data"]["id"]
    assert first["data"]["name"] == "boom"
    assert first["data"]["args"] == {}
    assert second["data"]["args"] == {"person": "Саня"}
    assert first["data"]["author"] == author
    assert first["ts"].endswith("+00:00")

    rebuilt = build_services(file_db)
    assert rebuilt.td.get_seq_head() == 2
    events = rebuilt.td.replay_events(0)
    assert [e["seq"] for e in events] == [1, 2]


def test_control_state_toggle_and_validation(file_db, tmp_path):
    services, _local, _img = _setup(file_db, tmp_path)
    by = {"tg_id": 1, "name": "Макс"}
    assert services.td.get_state() == {
        "blackout": False,
        "paused": False,
        "phase": "auto",
        "chat_media": True,
    }

    first = services.td.toggle_blackout(by)
    assert first["seq"] == 1
    assert first["data"] == {
        "action": "blackout",
        "value": True,
        "by": by,
    }
    second = services.td.toggle_blackout(by)
    assert second["data"]["value"] is False
    assert services.td.get_state()["blackout"] is False

    pause = services.td.apply_control("pause", True, by)
    assert pause["data"]["value"] is True
    assert services.td.get_state()["paused"] is True
    go = services.td.apply_control("pause", False, by)
    assert go["data"]["value"] is False

    phase = services.td.apply_control("phase", "peak", by)
    assert phase["data"]["value"] == "peak"
    assert services.td.get_state()["phase"] == "peak"
    missing = services.td.apply_control("phase", "invalid", by)
    assert missing is None
    bad_pause = services.td.apply_control("pause", "yes", by)
    assert bad_pause is None
    bad_action = services.td.apply_control("unknown", True, by)
    assert bad_action is None
    pads_control = services.td.apply_control("pads", False, by)
    assert pads_control is None

    seq_before = services.td.get_seq_head()
    nxt = services.td.apply_control("next", None, by)
    assert nxt["data"]["action"] == "next"
    assert nxt["data"]["value"] is None
    assert services.td.get_seq_head() == seq_before + 1
    assert services.td.apply_control("next", True, by) is None

    chat_off = services.td.apply_control("chat_media", False, by)
    assert chat_off["data"]["value"] is False
    assert services.td.get_state()["chat_media"] is False

    rebuilt = build_services(file_db)
    assert rebuilt.td.get_state() == {
        "blackout": False,
        "paused": False,
        "phase": "peak",
        "chat_media": False,
    }


def test_service_message_has_no_seq():
    message = build_td_message(
        "hello", {"seq_head": 0, "replay_from": 0, "state": {}}
    )
    assert "seq" not in message
    assert message["v"] == 1
    assert message["type"] == "hello"
    assert message["ts"].endswith("+00:00")


def test_replay_filters_control_and_old_commands(file_db, tmp_path):
    services, local_dir, _img = _setup(file_db, tmp_path)
    author = {"tg_id": 5, "name": "Саня", "username": "sanya"}
    photo = _import_photo(services, local_dir, unique="m1", message_id=10)
    old = services.td.emit_command(
        "boom",
        {},
        author,
        created_at=utcnow() - timedelta(seconds=31),
    )
    fresh = services.td.emit_command("snow", {}, author)
    control = services.td.apply_control(
        "pause", True, {"tg_id": 1, "name": "Макс"}
    )
    assert photo.public_id

    replay = services.td.replay_events(0)
    types = [e["type"] for e in replay]
    assert types == ["media.new", "command"]
    assert replay[1]["seq"] == fresh["seq"]
    all_events = services.td.list_events_after(0)
    assert [e["seq"] for e in all_events] == sorted(
        e["seq"] for e in all_events
    )
    assert old["seq"] in [e["seq"] for e in all_events]
    assert control["seq"] in [e["seq"] for e in all_events]

    after = services.td.replay_events(fresh["seq"])
    assert [e["type"] for e in after] == []


def test_media_removed_admin_ban_and_unban(file_db, tmp_path):
    services, local_dir, _img = _setup(file_db, tmp_path)
    services.users.create_user(
        user_id=55,
        username="badguy",
        first_name="Bad",
        last_name=None,
        is_admin=False,
        is_blacklisted=False,
    )
    services.users.create_user(
        user_id=56,
        username="good",
        first_name="Good",
        last_name=None,
        is_admin=False,
        is_blacklisted=False,
    )
    bad_first = _import_photo(
        services,
        local_dir,
        unique="bad-1",
        message_id=101,
        added_by=55,
        author_name="Bad",
        author_username="badguy",
    )
    bad_second = _import_photo(
        services,
        local_dir,
        unique="bad-2",
        message_id=102,
        added_by=55,
        author_name="Bad",
        author_username="badguy",
    )
    good = _import_photo(
        services,
        local_dir,
        unique="good-1",
        message_id=103,
        added_by=56,
        author_name="Good",
        author_username="good",
    )
    admin_by = {"tg_id": 1, "name": "Макс"}

    removed = services.td.remove_media_by_chat_message(
        -100, 101, admin_by
    )
    assert len(removed) == 1
    assert removed[0]["type"] == "media.removed"
    assert removed[0]["data"] == {
        "id": bad_first.public_id,
        "reason": "admin",
        "by": admin_by,
    }
    assert services.td.remove_media_by_chat_message(
        -100, 101, admin_by
    ) == []
    assert services.td.get_media_by_public_id(bad_first.public_id) is None

    result = services.td.ban_author("@BadGuy", admin_by)
    assert result.updated_users == 1
    assert len(result.events) == 1
    assert result.events[0]["data"]["id"] == bad_second.public_id
    assert result.events[0]["data"]["reason"] == "ban"
    assert services.users.get(55).is_blacklisted is True
    assert "badguy" in {
        tag for tag, _note, _created in services.blacklist.list()
    }
    assert services.td.ban_author("@badguy", admin_by).events == []
    assert services.td.get_media_by_public_id(good.public_id) is not None

    seq_before_unban = services.td.get_seq_head()
    updated = services.td.unban_author("@badguy")
    assert updated == 1
    assert services.users.get(55).is_blacklisted is False
    assert "badguy" not in {
        tag for tag, _note, _created in services.blacklist.list()
    }
    assert services.td.get_seq_head() == seq_before_unban
    assert services.td.get_media_by_public_id(bad_second.public_id) is None
    assert services.td.get_media_by_public_id(good.public_id) is not None

    unknown = services.td.ban_author("@nobody", admin_by)
    assert unknown.updated_users == 0
    assert "nobody" in {
        tag for tag, _note, _created in services.blacklist.list()
    }
    assert services.td.unban_author("@nobody") == 0


def test_status_update_and_staleness(file_db, tmp_path):
    services, _local, _img = _setup(file_db, tmp_path)
    initial = services.td.get_status()
    assert initial.data is None
    assert initial.is_stale() is True

    assert services.td.update_status(
        {"fps": 60, "scene": "liquid_metal", "phase": "peak", "queue": 3}
    )
    snap = services.td.get_status()
    assert snap.data["fps"] == 60
    assert snap.data["scene"] == "liquid_metal"
    assert snap.data["queue"] == 3
    assert snap.is_stale(now=utcnow()) is False
    assert snap.is_stale(now=utcnow() + timedelta(seconds=31)) is True
    assert services.td.update_status([]) is False  # type: ignore[arg-type]
    assert services.td.get_status().data["scene"] == "liquid_metal"


def test_record_media_shown_enqueues_single_reaction_job(
    file_db, tmp_path
):
    services, local_dir, _img = _setup(file_db, tmp_path)
    photo = _import_photo(
        services, local_dir, unique="shown-1", message_id=300
    )
    assert services.td.record_media_shown(photo.public_id) is True
    assert services.td.record_media_shown(photo.public_id) is True
    assert services.td.record_media_shown("m_unknown") is False

    job = services.outbox.claim_job(
        kinds=(OutboxJobKind.TD_MEDIA_SHOWN,)
    )
    assert job is not None
    assert job.kind == OutboxJobKind.TD_MEDIA_SHOWN.value
    assert job.payload == {
        "media_id": photo.public_id,
        "chat_id": -100,
        "message_id": 300,
    }
    assert services.outbox.claim_job(
        kinds=(OutboxJobKind.TD_MEDIA_SHOWN,)
    ) is None
    assert services.outbox.get_by_dedup(
        f"td:shown:{photo.public_id}"
    ) is not None


def test_event_lock_constant():
    assert LockKey.TD_EVENTS.value == "td:events"
