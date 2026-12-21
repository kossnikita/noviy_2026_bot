from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Message

from bot.config import Config
from bot.context import BotContext
from bot.plugins.system.photos.plugin import Plugin
from core.context import build_services
from core.services import MediaImportResult


def _message_payload(extra: dict) -> dict:
    return {
        "message_id": 77,
        "date": 0,
        "chat": {
            "id": -100,
            "type": "supergroup",
            "title": "Party",
            "available_reactions": None,
        },
        "from": {
            "id": 500,
            "is_bot": False,
            "first_name": "Guest",
            "username": "guest",
        },
        **extra,
    }


def _photo_message(
    unique_id: str = "photo-1",
    *,
    message_id: int = 77,
    media_group_id: str | None = None,
    chat_type: str = "supergroup",
    caption: str | None = "hello",
) -> Message:
    extra: dict = {
        "photo": [
            {
                "file_id": "small",
                "file_unique_id": unique_id + "-s",
                "width": 100,
                "height": 100,
            },
            {
                "file_id": "big",
                "file_unique_id": unique_id,
                "width": 1000,
                "height": 1000,
            },
        ]
    }
    if media_group_id:
        extra["media_group_id"] = media_group_id
    if caption is not None:
        extra["caption"] = caption
    payload = _message_payload(extra)
    payload["message_id"] = message_id
    payload["chat"] = {
        **payload["chat"],
        "type": chat_type,
    }
    return Message.model_validate(payload)


def _video_message(unique_id: str = "video-1", message_id: int = 78) -> Message:
    payload = _message_payload(
        {
            "video": {
                "file_id": "vid",
                "file_unique_id": unique_id,
                "width": 1280,
                "height": 720,
                "duration": 5,
                "mime_type": "video/mp4",
            },
            "caption": "clip",
        }
    )
    payload["message_id"] = message_id
    return Message.model_validate(payload)


def _video_note_message(
    unique_id: str = "note-1", message_id: int = 79
) -> Message:
    payload = _message_payload(
        {
            "video_note": {
                "file_id": "note",
                "file_unique_id": unique_id,
                "length": 240,
                "duration": 3,
            }
        }
    )
    payload["message_id"] = message_id
    return Message.model_validate(payload)


def _ctx(db, admin_id: int):
    services = build_services(db)
    cfg = Config(bot_token="42:TEST", admin_id=admin_id)
    return BotContext(services=services, admin_id=admin_id, config=cfg)


def _bot_with_file_paths(*file_paths: str) -> AsyncMock:
    bot = AsyncMock()
    bot.get_file = AsyncMock(
        side_effect=[
            SimpleNamespace(file_path=path) for path in file_paths
        ]
    )
    bot.download_file = AsyncMock()
    bot.set_message_reaction = AsyncMock()
    return bot


def _fake_success_import(calls: list):
    def _import(items, *, added_by, media_group_id=None):
        calls.append(
            {
                "items": list(items),
                "added_by": added_by,
                "media_group_id": media_group_id,
            }
        )
        return [
            MediaImportResult(
                created=True,
                photo=SimpleNamespace(
                    id=idx + 1, name=f"photo-{idx}.jpg"
                ),
                message_id=item.message_id,
                file_unique_id=item.file_unique_id,
                media_type=item.media_type,
            )
            for idx, item in enumerate(items)
        ]

    return _import


@pytest.mark.asyncio
async def test_photo_success_sets_fire_reaction_and_no_message(
    db, admin_id, monkeypatch
):
    plugin = Plugin(_ctx(db, admin_id))
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    bot = _bot_with_file_paths(
        "/app/data/telegram-bot-api/photos/a.jpg"
    )

    await plugin._on_group_photo(_photo_message(), bot)

    assert len(calls) == 1
    assert calls[0]["added_by"] == 500
    assert calls[0]["media_group_id"] is None
    item = calls[0]["items"][0]
    assert item.file_path == "/app/data/telegram-bot-api/photos/a.jpg"
    assert item.file_unique_id == "photo-1"
    assert item.media_type == "photo"
    assert item.chat_id == -100
    assert item.message_id == 77
    assert item.caption == "hello"

    bot.download_file.assert_not_awaited()
    bot.set_message_reaction.assert_awaited_once()
    kwargs = bot.set_message_reaction.await_args.kwargs
    assert kwargs["chat_id"] == -100
    assert kwargs["message_id"] == 77
    assert kwargs["reaction"][0].emoji == "🔥"
    bot.send_message.assert_not_awaited()
    bot.edit_message_text.assert_not_awaited()


@pytest.mark.asyncio
async def test_photo_get_file_error_sets_error_reaction_and_no_message(
    db, admin_id, monkeypatch
):
    plugin = Plugin(_ctx(db, admin_id))
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    bot = AsyncMock()
    bot.get_file = AsyncMock(side_effect=RuntimeError("getFile failed"))
    bot.set_message_reaction = AsyncMock()

    await plugin._on_group_photo(_photo_message("photo-err"), bot)

    assert calls == []
    bot.download_file.assert_not_awaited()
    bot.set_message_reaction.assert_awaited_once()
    emoji = bot.set_message_reaction.await_args.kwargs["reaction"][0].emoji
    assert emoji == "❌"
    assert emoji != "🔥"
    bot.send_message.assert_not_awaited()
    bot.edit_message_text.assert_not_awaited()


@pytest.mark.asyncio
async def test_photo_non_absolute_path_is_error_without_download(
    db, admin_id, monkeypatch
):
    plugin = Plugin(_ctx(db, admin_id))
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    bot = _bot_with_file_paths("photos/a.jpg")

    await plugin._on_group_photo(_photo_message(), bot)

    assert calls == []
    bot.download_file.assert_not_awaited()
    bot.set_message_reaction.assert_awaited_once()
    assert (
        bot.set_message_reaction.await_args.kwargs["reaction"][0].emoji
        == "❌"
    )


@pytest.mark.asyncio
async def test_photo_import_error_sets_error_reaction(
    db, admin_id, monkeypatch
):
    plugin = Plugin(_ctx(db, admin_id))

    def _failing_import(items, *, added_by, media_group_id=None):
        return [
            MediaImportResult(
                created=False,
                error="photo too small",
                message_id=items[0].message_id,
                file_unique_id=items[0].file_unique_id,
                media_type=items[0].media_type,
            )
        ]

    monkeypatch.setattr(plugin._photos, "import_media", _failing_import)
    bot = _bot_with_file_paths(
        "/app/data/telegram-bot-api/photos/a.jpg"
    )

    await plugin._on_group_photo(_photo_message(), bot)

    bot.set_message_reaction.assert_awaited_once()
    assert (
        bot.set_message_reaction.await_args.kwargs["reaction"][0].emoji
        == "❌"
    )


@pytest.mark.asyncio
async def test_photo_duplicate_is_silent(db, admin_id, monkeypatch):
    plugin = Plugin(_ctx(db, admin_id))

    def _duplicate_import(items, *, added_by, media_group_id=None):
        return [
            MediaImportResult(
                created=False,
                photo=SimpleNamespace(id=1, name="photo.jpg"),
                message_id=items[0].message_id,
                file_unique_id=items[0].file_unique_id,
                media_type=items[0].media_type,
            )
        ]

    monkeypatch.setattr(plugin._photos, "import_media", _duplicate_import)
    bot = _bot_with_file_paths(
        "/app/data/telegram-bot-api/photos/a.jpg"
    )

    await plugin._on_group_photo(_photo_message("dupe"), bot)

    bot.set_message_reaction.assert_not_awaited()
    bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_album_debounce_batches_one_import_call(
    db, admin_id, monkeypatch
):
    plugin = Plugin(_ctx(db, admin_id))
    plugin._album_debounce = 0.05
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    bot = _bot_with_file_paths(
        "/app/data/telegram-bot-api/photos/a.jpg",
        "/app/data/telegram-bot-api/photos/b.jpg",
    )

    await plugin._on_group_media(
        _photo_message("album-a", message_id=101, media_group_id="grp-1"),
        bot,
    )
    await plugin._on_group_media(
        _photo_message("album-b", message_id=102, media_group_id="grp-1"),
        bot,
    )

    assert calls == []
    await plugin.flush_pending()

    assert len(calls) == 1
    assert len(calls[0]["items"]) == 2
    assert calls[0]["media_group_id"] == "grp-1"
    assert calls[0]["added_by"] == 500
    assert [i.message_id for i in calls[0]["items"]] == [101, 102]
    assert bot.set_message_reaction.await_count == 2
    reacted_ids = {
        call.kwargs["message_id"]
        for call in bot.set_message_reaction.await_args_list
    }
    assert reacted_ids == {101, 102}


@pytest.mark.asyncio
async def test_album_flushes_after_debounce_timeout(
    db, admin_id, monkeypatch
):
    plugin = Plugin(_ctx(db, admin_id))
    plugin._album_debounce = 0.02
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    bot = _bot_with_file_paths(
        "/app/data/telegram-bot-api/photos/a.jpg",
        "/app/data/telegram-bot-api/photos/b.jpg",
    )

    await plugin._on_group_media(
        _photo_message("album-c", message_id=201, media_group_id="grp-2"),
        bot,
    )
    await plugin._on_group_media(
        _photo_message("album-d", message_id=202, media_group_id="grp-2"),
        bot,
    )
    assert calls == []
    await asyncio.sleep(0.15)

    assert len(calls) == 1
    assert [i.message_id for i in calls[0]["items"]] == [201, 202]
    assert bot.set_message_reaction.await_count == 2


@pytest.mark.asyncio
async def test_video_and_video_note_metadata_extracted(
    db, admin_id, monkeypatch
):
    plugin = Plugin(_ctx(db, admin_id))
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    bot = _bot_with_file_paths(
        "/app/data/telegram-bot-api/videos/v.mp4",
        "/app/data/telegram-bot-api/videos/n.mp4",
    )

    await plugin._on_group_media(_video_message(), bot)
    await plugin._on_group_media(_video_note_message(), bot)

    assert len(calls) == 2
    video_item = calls[0]["items"][0]
    assert video_item.media_type == "video"
    assert video_item.width == 1280
    assert video_item.height == 720
    assert video_item.duration == 5.0
    assert video_item.caption == "clip"
    assert video_item.message_date is not None
    note_item = calls[1]["items"][0]
    assert note_item.media_type == "video_note"
    assert note_item.width == 240
    assert note_item.height == 240
    assert note_item.duration == 3.0
    bot.download_file.assert_not_awaited()
    assert bot.set_message_reaction.await_count == 2


@pytest.mark.asyncio
async def test_private_chat_media_is_ignored(db, admin_id, monkeypatch):
    plugin = Plugin(_ctx(db, admin_id))
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    bot = _bot_with_file_paths(
        "/app/data/telegram-bot-api/photos/a.jpg"
    )

    await plugin._on_group_media(
        _photo_message("private-photo", chat_type="private"), bot
    )

    assert calls == []
    bot.get_file.assert_not_awaited()
    bot.set_message_reaction.assert_not_awaited()


def _document_video_message(
    unique_id: str = "doc-video-1", message_id: int = 80
) -> Message:
    payload = _message_payload(
        {
            "document": {
                "file_id": "doc-vid",
                "file_unique_id": unique_id,
                "file_name": "clip.mp4",
                "mime_type": "video/mp4",
                "file_size": 1234,
            },
        }
    )
    payload["message_id"] = message_id
    return Message.model_validate(payload)


def _gif_message(message_id: int = 81) -> Message:
    payload = _message_payload(
        {
            "animation": {
                "file_id": "anim",
                "file_unique_id": "anim-1",
                "width": 320,
                "height": 240,
                "duration": 2,
            },
            "document": {
                "file_id": "anim",
                "file_unique_id": "anim-1",
                "file_name": "a.mp4",
                "mime_type": "video/mp4",
            },
        }
    )
    payload["message_id"] = message_id
    return Message.model_validate(payload)



@pytest.mark.asyncio
async def test_disabled_media_import_skips_download_processing_and_event(
    db, admin_id, monkeypatch
):
    ctx = _ctx(db, admin_id)
    plugin = Plugin(ctx)
    ctx.services.settings.set("guest_features_enabled", "0")
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    notify = AsyncMock()
    monkeypatch.setattr(plugin._ctx.services.td_bus, "notify", notify)
    bot = _bot_with_file_paths(
        "/app/data/telegram-bot-api/photos/a.jpg"
    )

    await plugin._on_group_media(_photo_message("disabled-photo"), bot)

    assert calls == []
    bot.get_file.assert_not_awaited()
    bot.set_message_reaction.assert_not_awaited()
    notify.assert_not_awaited()


@pytest.mark.asyncio
async def test_disabled_media_import_cancels_queued_album_processing(
    db, admin_id, monkeypatch
):
    ctx = _ctx(db, admin_id)
    plugin = Plugin(ctx)
    plugin._album_debounce = 1.0
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    bot = _bot_with_file_paths(
        "/app/data/telegram-bot-api/photos/a.jpg",
        "/app/data/telegram-bot-api/photos/b.jpg",
    )

    await plugin._on_group_media(
        _photo_message("queued-a", message_id=301, media_group_id="grp-off"),
        bot,
    )
    ctx.services.settings.set("guest_features_enabled", "0")
    await plugin.flush_pending()

    assert calls == []
    bot.get_file.assert_not_awaited()
    bot.set_message_reaction.assert_not_awaited()


@pytest.mark.asyncio
async def test_video_document_is_imported_with_author(
    db, admin_id, monkeypatch
):
    plugin = Plugin(_ctx(db, admin_id))
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    notify = AsyncMock()
    monkeypatch.setattr(plugin._ctx.services.td_bus, "notify", notify)
    bot = _bot_with_file_paths(
        "/app/data/telegram-bot-api/videos/clip.mp4"
    )

    await plugin._on_group_media(_document_video_message(), bot)

    assert len(calls) == 1
    item = calls[0]["items"][0]
    assert item.media_type == "video"
    assert item.file_unique_id == "doc-video-1"
    assert item.author_name == "Guest"
    assert item.author_username == "guest"
    assert item.chat_id == -100
    assert item.message_id == 80
    bot.set_message_reaction.assert_awaited_once()
    notify.assert_awaited_once()


@pytest.mark.asyncio
async def test_gif_animation_is_ignored(db, admin_id, monkeypatch):
    plugin = Plugin(_ctx(db, admin_id))
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    bot = _bot_with_file_paths(
        "/app/data/telegram-bot-api/videos/a.mp4"
    )

    await plugin._on_group_media(_gif_message(), bot)

    assert calls == []
    bot.get_file.assert_not_awaited()
    bot.set_message_reaction.assert_not_awaited()


@pytest.mark.asyncio
async def test_non_video_document_is_ignored(
    db, admin_id, monkeypatch
):
    plugin = Plugin(_ctx(db, admin_id))
    calls: list = []
    monkeypatch.setattr(
        plugin._photos,
        "import_media",
        _fake_success_import(calls),
    )
    payload = _message_payload(
        {
            "document": {
                "file_id": "doc",
                "file_unique_id": "doc-1",
                "file_name": "doc.pdf",
                "mime_type": "application/pdf",
            },
        }
    )
    message = Message.model_validate(payload)
    bot = _bot_with_file_paths("/app/data/telegram-bot-api/doc.pdf")

    await plugin._on_group_media(message, bot)

    assert calls == []
    bot.get_file.assert_not_awaited()
    bot.set_message_reaction.assert_not_awaited()
