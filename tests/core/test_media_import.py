from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import core.services.photos as photos_module
from core.context import build_services
from core.media_processing import (
    MediaProcessingError,
    MediaRejected,
    ProcessedMedia,
)
from core.services import MediaImportItem
from core.storage import LocalStorage, S3Storage


class FakeProcessor:
    def __init__(self, *, errors: dict[str, Exception] | None = None):
        self.calls: list[tuple[Path, str]] = []
        self.errors = errors or {}

    def process(
        self, input_path: Path, media_type: str, output_dir: Path
    ) -> ProcessedMedia:
        self.calls.append((Path(input_path), media_type))
        name = Path(input_path).name
        if name in self.errors:
            raise self.errors[name]
        ext = "jpg" if media_type == "photo" else "mp4"
        out = Path(output_dir) / f"processed.{ext}"
        if media_type == "photo":
            data = b"PROCESSED-JPEG:" + name.encode()
            out.write_bytes(data)
            return ProcessedMedia(
                path=out,
                media_type="photo",
                mime_type="image/jpeg",
                extension="jpg",
                width=800,
                height=600,
                duration=None,
                source_duration=None,
                fps=None,
                file_size=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
            )
        data = b"PROCESSED-MP4:" + name.encode()
        out.write_bytes(data)
        return ProcessedMedia(
            path=out,
            media_type=media_type,
            mime_type="video/mp4",
            extension="mp4",
            width=720,
            height=1280,
            duration=15.0,
            source_duration=20.5,
            fps=30,
            file_size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )


class FakeS3Client:
    def __init__(self) -> None:
        self.puts: list[dict] = []
        self.deletes: list[dict] = []
        self.presigned: list[dict] = []

    def put_object(self, **kwargs):
        body = kwargs.get("Body")
        data = body.read() if hasattr(body, "read") else body
        self.puts.append({**kwargs, "Body": data})
        return {}

    def delete_object(self, **kwargs):
        self.deletes.append(kwargs)
        return {}

    def generate_presigned_url(
        self, client_method, *, Params=None, ExpiresIn=None, **kwargs
    ):
        params = Params or {}
        self.presigned.append(
            {
                "method": client_method,
                "Params": params,
                "ExpiresIn": ExpiresIn,
            }
        )
        return (
            f"https://cdn.example.com/{params.get('Key')}"
            f"?X-Amz-Expires={ExpiresIn}&X-Amz-Signature=fake"
        )


def _cache_file(local_dir: Path, name: str, data: bytes = b"original") -> Path:
    path = local_dir / "photos" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_import_photo_stores_only_processed_file_and_metadata(
    file_db, tmp_path
):
    local_dir = tmp_path / "telegram-bot-api"
    img_dir = tmp_path / "img"
    processor = FakeProcessor()
    storage = LocalStorage(img_dir)
    services = build_services(
        file_db,
        storage=storage,
        processor=processor,
        local_data_dir=local_dir,
    )
    original = _cache_file(local_dir, "orig.jpg", b"RAW-ORIGINAL")
    item = MediaImportItem(
        file_path=str(original),
        file_unique_id="uniq-photo",
        media_type="photo",
        chat_id=-100,
        message_id=11,
        caption="caption",
        message_date=datetime(2026, 12, 20, 12, 30, tzinfo=UTC),
    )

    results = services.photos.import_media([item], added_by=42)

    assert len(results) == 1
    result = results[0]
    assert result.created is True
    assert result.error is None
    assert result.message_id == 11
    assert result.file_unique_id == "uniq-photo"
    assert result.media_type == "photo"
    assert result.photo is not None
    public_id = result.photo.public_id
    assert public_id and public_id.startswith("m_")

    stored_path = img_dir / f"{public_id}.jpg"
    assert stored_path.exists()
    assert stored_path.read_bytes().startswith(b"PROCESSED-JPEG:")
    assert b"RAW-ORIGINAL" not in stored_path.read_bytes()
    assert not original.exists()
    assert len(processor.calls) == 1
    assert processor.calls[0][1] == "photo"

    photo = services.photos.get_photo(result.photo.id)
    assert photo.name == f"{public_id}.jpg"
    assert photo.url == f"/media/{public_id}.jpg"
    assert photo.added_by == 42
    assert photo.file_unique_id == "uniq-photo"
    assert photo.media_type == "photo"
    assert photo.mime_type == "image/jpeg"
    assert photo.width == 800
    assert photo.height == 600
    assert photo.duration is None
    assert photo.source_duration is None
    assert photo.fps is None
    assert photo.sha256 == hashlib.sha256(stored_path.read_bytes()).hexdigest()
    assert photo.file_size == stored_path.stat().st_size
    assert photo.media_group_id is None
    assert photo.chat_id == -100
    assert photo.message_id == 11
    assert photo.caption == "caption"
    assert photo.message_date == datetime(2026, 12, 20, 12, 30)
    assert photo.tags == []
    assert photo.person is None

    events = services.td.list_events_after(0)
    assert len(events) == 1
    event = events[0]
    assert event["type"] == "media.new"
    data = event["data"]
    assert data["id"] == public_id
    assert data["kind"] == "photo"
    assert data["url"] == f"/media/{public_id}.jpg"
    assert data["sha256"] == photo.sha256
    assert data["size_bytes"] == photo.file_size
    assert data["width"] == 800
    assert data["height"] == 600
    assert "duration_s" not in data
    assert "fps" not in data
    assert data["tags"] == []
    assert data["person"] is None
    assert data["author"] == {
        "tg_id": 42,
        "name": "ID 42",
        "username": None,
    }
    assert data["tg"] == {"chat_id": -100, "message_id": 11}
    assert data["created_at"].endswith("+00:00")


def test_import_video_and_video_note_in_album(file_db, tmp_path):
    local_dir = tmp_path / "telegram-bot-api"
    img_dir = tmp_path / "img"
    processor = FakeProcessor()
    services = build_services(
        file_db,
        storage=LocalStorage(img_dir),
        processor=processor,
        local_data_dir=local_dir,
    )
    video = _cache_file(local_dir, "v.mp4", b"RAW-VIDEO")
    note = _cache_file(local_dir, "n.mp4", b"RAW-NOTE")
    items = [
        MediaImportItem(
            file_path=str(video),
            file_unique_id="uniq-video",
            media_type="video",
            chat_id=-100,
            message_id=21,
        ),
        MediaImportItem(
            file_path=str(note),
            file_unique_id="uniq-note",
            media_type="video_note",
            chat_id=-100,
            message_id=22,
            width=240,
            height=240,
            duration=3.0,
        ),
    ]

    results = services.photos.import_media(
        items, added_by=7, media_group_id="grp-1"
    )

    assert [r.created for r in results] == [True, True]
    assert [r.media_type for r in results] == ["video", "video_note"]
    assert not video.exists()
    assert not note.exists()
    names = [r.photo.name for r in results]
    assert names[0] == f"{results[0].photo.public_id}.mp4"
    assert names[1] == f"{results[1].photo.public_id}.mp4"
    assert (img_dir / names[0]).exists()
    assert (img_dir / names[1]).exists()
    assert [c[1] for c in processor.calls] == ["video", "video_note"]

    for result, media_type, name in (
        (results[0], "video", names[0]),
        (results[1], "video_note", names[1]),
    ):
        photo = services.photos.get_photo(result.photo.id)
        assert photo.media_type == media_type
        assert photo.name == name
        assert photo.mime_type == "video/mp4"
        assert photo.width == 720
        assert photo.height == 1280
        assert photo.duration == 15.0
        assert photo.source_duration == 20.5
        assert photo.fps == 30
        assert photo.file_size == (img_dir / name).stat().st_size
        assert photo.media_group_id == "grp-1"
        assert photo.chat_id == -100
    note_events = [
        e for e in services.td.list_events_after(0)
        if e["data"]["id"] == results[1].photo.public_id
    ]
    assert note_events[0]["data"]["kind"] == "video"
    assert note_events[0]["data"]["tags"] == ["circle"]
    assert note_events[0]["data"]["duration_s"] == 15.0
    assert note_events[0]["data"]["source_duration_s"] == 20.5
    assert note_events[0]["data"]["fps"] == 30


def test_import_rejects_path_outside_local_data_dir(file_db, tmp_path):
    local_dir = tmp_path / "telegram-bot-api"
    local_dir.mkdir(parents=True)
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"outside")
    processor = FakeProcessor()
    img_dir = tmp_path / "img"
    services = build_services(
        file_db,
        storage=LocalStorage(img_dir),
        processor=processor,
        local_data_dir=local_dir,
    )

    results = services.photos.import_media(
        [
            MediaImportItem(
                file_path=str(outside),
                file_unique_id="outside-1",
                media_type="photo",
                message_id=30,
            )
        ],
        added_by=1,
    )

    assert results[0].created is False
    assert results[0].error
    assert results[0].photo is None
    assert outside.exists()
    assert outside.read_bytes() == b"outside"
    assert processor.calls == []
    assert services.photos.list_photos() == []
    assert not img_dir.exists() or not list(img_dir.iterdir())


def test_import_rejects_relative_path(file_db, tmp_path):
    local_dir = tmp_path / "telegram-bot-api"
    _cache_file(local_dir, "rel.jpg")
    processor = FakeProcessor()
    services = build_services(
        file_db,
        storage=LocalStorage(tmp_path / "img"),
        processor=processor,
        local_data_dir=local_dir,
    )
    results = services.photos.import_media(
        [
            MediaImportItem(
                file_path="photos/rel.jpg",
                file_unique_id="rel-1",
                media_type="photo",
            )
        ],
        added_by=1,
    )
    assert results[0].created is False
    assert "absolute" in (results[0].error or "")
    assert processor.calls == []


def test_import_batch_errors_do_not_stop_other_items(file_db, tmp_path):
    local_dir = tmp_path / "telegram-bot-api"
    img_dir = tmp_path / "img"
    processor = FakeProcessor(
        errors={
            "small.jpg": MediaRejected(
                "photo short side 100px is below 320px"
            ),
            "bad.mp4": MediaProcessingError("ffmpeg failed"),
        }
    )
    services = build_services(
        file_db,
        storage=LocalStorage(img_dir),
        processor=processor,
        local_data_dir=local_dir,
    )
    small = _cache_file(local_dir, "small.jpg")
    bad = _cache_file(local_dir, "bad.mp4")
    ok = _cache_file(local_dir, "ok.jpg")
    items = [
        MediaImportItem(
            file_path=str(small),
            file_unique_id="small-1",
            media_type="photo",
            message_id=1,
        ),
        MediaImportItem(
            file_path=str(bad),
            file_unique_id="bad-1",
            media_type="video",
            message_id=2,
        ),
        MediaImportItem(
            file_path=str(ok),
            file_unique_id="ok-1",
            media_type="photo",
            message_id=3,
        ),
    ]

    results = services.photos.import_media(items, added_by=5)

    assert results[0].created is False and results[0].error
    assert results[1].created is False and "ffmpeg failed" in results[1].error
    assert results[2].created is True and results[2].error is None
    assert not small.exists()
    assert not bad.exists()
    assert not ok.exists()
    photos = services.photos.list_photos()
    assert len(photos) == 1
    assert photos[0].name == f"{photos[0].public_id}.jpg"
    assert len(list(img_dir.iterdir())) == 1
    assert len(services.td.list_events_after(0)) == 1


def test_import_duplicate_returns_existing_and_skips_processing(
    file_db, tmp_path
):
    local_dir = tmp_path / "telegram-bot-api"
    img_dir = tmp_path / "img"
    processor = FakeProcessor()
    services = build_services(
        file_db,
        storage=LocalStorage(img_dir),
        processor=processor,
        local_data_dir=local_dir,
    )
    first_file = _cache_file(local_dir, "first.jpg")
    first = services.photos.import_media(
        [
            MediaImportItem(
                file_path=str(first_file),
                file_unique_id="dup-1",
                media_type="photo",
                message_id=40,
            )
        ],
        added_by=1,
    )[0]
    assert first.created is True
    assert len(processor.calls) == 1

    second_file = _cache_file(local_dir, "second.jpg", b"other")
    second = services.photos.import_media(
        [
            MediaImportItem(
                file_path=str(second_file),
                file_unique_id="dup-1",
                media_type="photo",
                message_id=41,
            )
        ],
        added_by=2,
    )[0]
    assert second.created is False
    assert second.error is None
    assert second.photo is not None
    assert second.photo.id == first.photo.id
    assert second.message_id == 41
    assert len(processor.calls) == 1
    assert not second_file.exists()
    assert len(services.photos.list_photos()) == 1
    assert (img_dir / first.photo.name).exists()
    assert len(services.td.list_events_after(0)) == 1


def test_import_concurrent_same_unique_id_creates_one_row(
    file_db, tmp_path
):
    local_dir = tmp_path / "telegram-bot-api"
    img_dir = tmp_path / "img"
    processor = FakeProcessor()
    services = build_services(
        file_db,
        storage=LocalStorage(img_dir),
        processor=processor,
        local_data_dir=local_dir,
    )
    file_a = _cache_file(local_dir, "a.jpg", b"a")
    file_b = _cache_file(local_dir, "b.jpg", b"b")
    barrier = __import__("threading").Barrier(2)

    def _run(path: Path, message_id: int):
        barrier.wait()
        return services.photos.import_media(
            [
                MediaImportItem(
                    file_path=str(path),
                    file_unique_id="race-1",
                    media_type="photo",
                    message_id=message_id,
                )
            ],
            added_by=1,
        )[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run, file_a, 50)
        f2 = pool.submit(_run, file_b, 51)
        results = [f1.result(), f2.result()]

    assert sorted(r.created for r in results) == [False, True]
    assert results[0].photo.id == results[1].photo.id
    assert results[0].error is None and results[1].error is None
    assert len(services.photos.list_photos()) == 1
    assert not file_a.exists()
    assert not file_b.exists()
    assert (img_dir / results[0].photo.name).exists()
    assert len(services.td.list_events_after(0)) == 1


def test_import_cleans_stored_file_on_db_failure(
    file_db, tmp_path, monkeypatch
):
    local_dir = tmp_path / "telegram-bot-api"
    img_dir = tmp_path / "img"
    processor = FakeProcessor()
    services = build_services(
        file_db,
        storage=LocalStorage(img_dir),
        processor=processor,
        local_data_dir=local_dir,
    )
    original = _cache_file(local_dir, "fail.jpg")

    def _boom(*args, **kwargs):
        raise RuntimeError("db write failed")

    monkeypatch.setattr(photos_module, "insert_and_return_scalar", _boom)
    results = services.photos.import_media(
        [
            MediaImportItem(
                file_path=str(original),
                file_unique_id="fail-1",
                media_type="photo",
                message_id=60,
            )
        ],
        added_by=1,
    )

    assert results[0].created is False
    assert "db write failed" in (results[0].error or "")
    assert not original.exists()
    assert not img_dir.exists() or not list(img_dir.iterdir())
    assert services.photos.list_photos() == []
    assert services.td.list_events_after(0) == []


def test_import_with_s3_storage(file_db, tmp_path):
    local_dir = tmp_path / "telegram-bot-api"
    client = FakeS3Client()
    storage = S3Storage(
        client=client,
        bucket="party",
        prefix="media",
        public_base_url="https://cdn.example.com",
    )
    processor = FakeProcessor()
    services = build_services(
        file_db,
        storage=storage,
        processor=processor,
        local_data_dir=local_dir,
    )
    original = _cache_file(local_dir, "s3.jpg")

    results = services.photos.import_media(
        [
            MediaImportItem(
                file_path=str(original),
                file_unique_id="s3-1",
                media_type="photo",
                message_id=70,
            )
        ],
        added_by=9,
    )

    assert results[0].created is True
    photo = results[0].photo
    assert photo.url == (
        f"https://cdn.example.com/media/{photo.public_id}.jpg"
        "?X-Amz-Expires=86400&X-Amz-Signature=fake"
    )
    assert photo.name == f"{photo.public_id}.jpg"
    assert client.presigned[-1] == {
        "method": "get_object",
        "Params": {
            "Bucket": "party",
            "Key": f"media/{photo.public_id}.jpg",
        },
        "ExpiresIn": 86400,
    }
    assert len(client.puts) == 1
    put = client.puts[0]
    assert put["Bucket"] == "party"
    assert put["Key"] == f"media/{photo.public_id}.jpg"
    assert put["ContentType"] == "image/jpeg"
    assert put["Body"].startswith(b"PROCESSED-JPEG:")
    assert not original.exists()
    assert not (tmp_path / "img").exists()
    assert client.deletes == []


def test_import_selfie_caption_sets_face_tag_and_person(
    file_db, tmp_path
):
    local_dir = tmp_path / "telegram-bot-api"
    img_dir = tmp_path / "img"
    processor = FakeProcessor()
    services = build_services(
        file_db,
        storage=LocalStorage(
            img_dir, public_base_url="https://party.example"
        ),
        processor=processor,
        local_data_dir=local_dir,
    )
    original = _cache_file(local_dir, "selfie.jpg")
    result = services.photos.import_media(
        [
            MediaImportItem(
                file_path=str(original),
                file_unique_id="selfie-1",
                media_type="photo",
                chat_id=-100,
                message_id=81,
                caption="/я Саня",
                author_name="Александр",
                author_username="sanya",
            )
        ],
        added_by=123,
    )[0]
    assert result.created is True
    photo = services.photos.get_photo(result.photo.id)
    assert photo.tags == ["face"]
    assert photo.person == "Саня"
    assert photo.url.startswith("https://party.example/media/m_")
    event = services.td.list_events_after(0)[0]
    data = event["data"]
    assert data["tags"] == ["face"]
    assert data["person"] == "Саня"
    assert data["caption"] == "/я Саня"
    assert data["author"] == {
        "tg_id": 123,
        "name": "Александр",
        "username": "sanya",
    }
    assert data["url"] == photo.url

    me_file = _cache_file(local_dir, "selfie2.jpg")
    result2 = services.photos.import_media(
        [
            MediaImportItem(
                file_path=str(me_file),
                file_unique_id="selfie-2",
                media_type="photo",
                caption="/me Маша",
                author_name="Александр",
                author_username="sanya",
            )
        ],
        added_by=123,
    )[0]
    photo2 = services.photos.get_photo(result2.photo.id)
    assert photo2.tags == ["face"]
    assert photo2.person == "Маша"


def test_import_rejects_blacklisted_author(file_db, tmp_path):
    local_dir = tmp_path / "telegram-bot-api"
    img_dir = tmp_path / "img"
    processor = FakeProcessor()
    services = build_services(
        file_db,
        storage=LocalStorage(img_dir),
        processor=processor,
        local_data_dir=local_dir,
    )
    services.users.create_user(
        user_id=55,
        username="badguy",
        first_name="Bad",
        last_name=None,
        is_admin=False,
        is_blacklisted=True,
    )
    original = _cache_file(local_dir, "bad.jpg")
    result = services.photos.import_media(
        [
            MediaImportItem(
                file_path=str(original),
                file_unique_id="banned-1",
                media_type="photo",
                message_id=90,
                author_username="badguy",
            )
        ],
        added_by=55,
    )[0]
    assert result.created is False
    assert result.error and "blacklisted" in result.error
    assert not original.exists()
    assert services.photos.list_photos() == []
    assert services.td.list_events_after(0) == []

    other = _cache_file(local_dir, "ok.jpg")
    ok_result = services.photos.import_media(
        [
            MediaImportItem(
                file_path=str(other),
                file_unique_id="ok-1",
                media_type="photo",
                message_id=91,
                author_username="guest",
            )
        ],
        added_by=56,
    )[0]
    assert ok_result.created is True
