from __future__ import annotations

import pytest
from aiogram import Dispatcher, Router
from aiogram.methods import SendMessage
from aiogram.types import Update

from bot.config import Config
from bot.context import BotContext
from bot.plugins.system.td.plugin import Plugin
from bot.schedulers.td_shown import process_td_media_shown
from core.context import build_services
from core.models import Photo


def _ctx(db, admin_id: int) -> BotContext:
    services = build_services(db)
    if not services.users.exists(admin_id):
        services.users.create_user(
            user_id=admin_id,
            username="admin",
            first_name="Admin",
            last_name=None,
            is_admin=True,
            is_blacklisted=False,
        )
    cfg = Config(bot_token="42:TEST", admin_id=admin_id)
    return BotContext(services=services, config=cfg)


def _update(
    *,
    update_id: int,
    text: str,
    chat_id: int = -100,
    user_id: int = 500,
    chat_type: str = "supergroup",
    username: str = "guest",
    first_name: str = "Guest",
    reply_to: dict | None = None,
) -> Update:
    message: dict = {
        "message_id": update_id,
        "date": 0,
        "chat": {"id": chat_id, "type": chat_type, "title": "Party"},
        "from": {
            "id": user_id,
            "is_bot": False,
            "first_name": first_name,
            "username": username,
        },
        "text": text,
    }
    if reply_to is not None:
        message["reply_to_message"] = reply_to
    return Update.model_validate({"update_id": update_id, "message": message})


def _reply_payload(
    *,
    message_id: int = 500,
    chat_id: int = -100,
    text: str | None = None,
) -> dict:
    payload = {
        "message_id": message_id,
        "date": 0,
        "chat": {"id": chat_id, "type": "supergroup", "title": "Party"},
        "from": {
            "id": 555,
            "is_bot": False,
            "first_name": "Author",
            "username": "author",
        },
    }
    if text:
        payload["text"] = text
    return payload


def _add_media(
    db,
    public_id: str = "m_test1",
    *,
    chat_id: int = -100,
    message_id: int = 500,
    added_by: int = 555,
) -> Photo:
    with db.session() as s:
        row = Photo(
            name=f"{public_id}.jpg",
            url=f"/media/{public_id}.jpg",
            added_by=added_by,
            public_id=public_id,
            media_type="photo",
            chat_id=chat_id,
            message_id=message_id,
        )
        s.add(row)
        s.commit()
        return row


def _plugin_dispatcher(ctx: BotContext):
    plugin = Plugin(ctx)
    router = Router(name="td_test")
    plugin.register_group(router)
    plugin.register_admin(router)
    dp = Dispatcher()
    dp.include_router(router)
    return plugin, dp


def _events(services):
    return services.td.list_events_after(0)


def _sent_texts(session) -> list[str]:
    return [
        req.method.text or ""
        for req in session.requests
        if isinstance(req.method, SendMessage)
    ]


@pytest.mark.asyncio
async def test_guest_commands_aliases_and_args(
    db, bot_and_session, admin_id
):
    bot, _session = bot_and_session
    ctx = _ctx(db, admin_id)
    plugin, dp = _plugin_dispatcher(ctx)
    services = ctx.services
    _add_media(db, "m_face1", message_id=500)

    async def _feed(update_id: int, text: str, **kwargs):
        plugin._user_last.clear()
        plugin._chat_last.clear()
        await dp.feed_update(
            bot,
            _update(update_id=update_id, text=text, **kwargs),
        )

    await _feed(1, "/boom", user_id=1)
    events = _events(services)
    assert len(events) == 1
    assert events[0]["data"]["name"] == "boom"
    assert events[0]["data"]["args"] == {}
    assert events[0]["data"]["author"] == {
        "tg_id": 1,
        "name": "Guest",
        "username": "guest",
    }

    await _feed(2, "/бум@mybot", user_id=2)
    await _feed(3, "/heads Саня", user_id=3)
    await _feed(4, "/головы Маша", user_id=4)
    await _feed(
        5,
        "/face",
        user_id=5,
        reply_to=_reply_payload(message_id=500),
    )
    await _feed(
        6,
        "/лицо",
        user_id=6,
        reply_to=_reply_payload(message_id=500),
    )
    await _feed(7, "/snow@Bot", user_id=7)
    await _feed(8, "/снег", user_id=8)
    await _feed(9, "/salute", user_id=9)
    await _feed(10, "/салют", user_id=10)

    events = _events(services)
    by_name = [(e["data"]["name"], e["data"]["args"]) for e in events]
    assert by_name == [
        ("boom", {}),
        ("boom", {}),
        ("heads", {"person": "Саня"}),
        ("heads", {"person": "Маша"}),
        ("face", {"media_id": "m_face1"}),
        ("face", {"media_id": "m_face1"}),
        ("snow", {}),
        ("snow", {}),
        ("salute", {}),
        ("salute", {}),
    ]


@pytest.mark.asyncio
async def test_guest_command_validation_and_private_ignored(
    db, bot_and_session, admin_id
):
    bot, _session = bot_and_session
    ctx = _ctx(db, admin_id)
    _plugin, dp = _plugin_dispatcher(ctx)
    services = ctx.services

    await dp.feed_update(
        bot, _update(update_id=1, text="/heads", user_id=1)
    )
    await dp.feed_update(
        bot, _update(update_id=2, text="/face", user_id=2)
    )
    await dp.feed_update(
        bot,
        _update(
            update_id=3,
            text="/face",
            user_id=3,
            reply_to=_reply_payload(message_id=999),
        ),
    )
    await dp.feed_update(
        bot,
        _update(
            update_id=4,
            text="/boom",
            user_id=4,
            chat_type="private",
            chat_id=44,
        ),
    )
    assert _events(services) == []



@pytest.mark.asyncio
async def test_guest_commands_disabled_by_setting_but_admin_controls_work(
    db, bot_and_session, admin_id
):
    bot, _session = bot_and_session
    ctx = _ctx(db, admin_id)
    plugin, dp = _plugin_dispatcher(ctx)
    services = ctx.services
    services.settings.set("guest_features_enabled", "0")

    await dp.feed_update(
        bot, _update(update_id=1, text="/boom", user_id=1)
    )
    assert _events(services) == []
    assert plugin._user_last == {}

    await dp.feed_update(
        bot,
        _update(
            update_id=2,
            text="/pause",
            user_id=admin_id,
            username="admin",
            first_name="Admin",
        ),
    )
    assert services.td.get_state()["paused"] is True
    assert _events(services)[-1]["data"]["action"] == "pause"

    services.settings.set("guest_features_enabled", "1")
    await dp.feed_update(
        bot, _update(update_id=3, text="/boom", user_id=2)
    )
    assert _events(services)[-1]["type"] == "command"
    assert _events(services)[-1]["data"]["name"] == "boom"


@pytest.mark.asyncio
async def test_guest_rate_limits(db, bot_and_session, admin_id):
    bot, _session = bot_and_session
    ctx = _ctx(db, admin_id)
    plugin, dp = _plugin_dispatcher(ctx)
    services = ctx.services

    await dp.feed_update(
        bot, _update(update_id=1, text="/boom", user_id=1)
    )
    await dp.feed_update(
        bot, _update(update_id=2, text="/snow", user_id=1)
    )
    await dp.feed_update(
        bot, _update(update_id=3, text="/salute", user_id=2)
    )
    assert len(_events(services)) == 1

    plugin._chat_last.clear()
    await dp.feed_update(
        bot, _update(update_id=4, text="/snow", user_id=1)
    )
    assert len(_events(services)) == 1
    await dp.feed_update(
        bot, _update(update_id=5, text="/salute", user_id=2)
    )
    assert len(_events(services)) == 2

    plugin._user_last.clear()
    plugin._chat_last.clear()
    await dp.feed_update(
        bot, _update(update_id=6, text="/boom", user_id=3)
    )
    assert len(_events(services)) == 3


@pytest.mark.asyncio
async def test_admin_controls_via_admin_id_and_user_flag(
    db, bot_and_session, admin_id
):
    bot, _session = bot_and_session
    ctx = _ctx(db, admin_id)
    _plugin, dp = _plugin_dispatcher(ctx)
    services = ctx.services

    await dp.feed_update(
        bot,
        _update(
            update_id=1,
            text="/black",
            user_id=500,
            username="notadmin",
        ),
    )
    assert services.td.get_state()["blackout"] is False
    assert _events(services) == []

    await dp.feed_update(
        bot,
        _update(
            update_id=2,
            text="/black",
            user_id=admin_id,
            chat_type="private",
            chat_id=admin_id,
            username="admin",
            first_name="Admin",
        ),
    )
    assert services.td.get_state()["blackout"] is True
    event = _events(services)[-1]
    assert event["type"] == "control"
    assert event["data"] == {
        "action": "blackout",
        "value": True,
        "by": {"tg_id": admin_id, "name": "Admin"},
    }

    await dp.feed_update(
        bot,
        _update(
            update_id=3,
            text="/black",
            user_id=admin_id,
            chat_type="private",
            chat_id=admin_id,
            username="admin",
            first_name="Admin",
        ),
    )
    assert services.td.get_state()["blackout"] is False
    assert _events(services)[-1]["data"]["value"] is False

    services.users.create_user(
        user_id=777,
        username="helper",
        first_name="Helper",
        last_name=None,
        is_admin=True,
        is_blacklisted=False,
    )
    await dp.feed_update(
        bot,
        _update(update_id=4, text="/pause", user_id=777, username="helper"),
    )
    assert services.td.get_state()["paused"] is True
    await dp.feed_update(
        bot,
        _update(update_id=5, text="/go", user_id=777, username="helper"),
    )
    assert services.td.get_state()["paused"] is False
    await dp.feed_update(
        bot,
        _update(update_id=6, text="/next", user_id=777, username="helper"),
    )
    assert _events(services)[-1]["data"]["action"] == "next"
    assert _events(services)[-1]["data"]["value"] is None
    await dp.feed_update(
        bot,
        _update(
            update_id=7,
            text="/phase peak",
            user_id=777,
            username="helper",
        ),
    )
    assert services.td.get_state()["phase"] == "peak"
    seq_before = services.td.get_seq_head()
    await dp.feed_update(
        bot,
        _update(
            update_id=8,
            text="/phase invalid",
            user_id=777,
            username="helper",
        ),
    )
    assert services.td.get_seq_head() == seq_before
    await dp.feed_update(
        bot,
        _update(update_id=9, text="/chat off", user_id=777),
    )
    assert services.td.get_state()["chat_media"] is False
    await dp.feed_update(
        bot,
        _update(update_id=10, text="/chat on", user_id=777),
    )
    assert services.td.get_state()["chat_media"] is True
    seq_before = services.td.get_seq_head()
    await dp.feed_update(
        bot,
        _update(update_id=11, text="/pads off", user_id=777),
    )
    assert services.td.get_seq_head() == seq_before


@pytest.mark.asyncio
async def test_admin_del_ban_unban_and_status(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _ctx(db, admin_id)
    _plugin, dp = _plugin_dispatcher(ctx)
    services = ctx.services
    services.users.create_user(
        user_id=555,
        username="author",
        first_name="Author",
        last_name=None,
        is_admin=False,
        is_blacklisted=False,
    )
    first = _add_media(
        db, "m_del1", message_id=500, added_by=555
    )
    second = _add_media(
        db, "m_del2", message_id=501, added_by=555
    )

    await dp.feed_update(
        bot,
        _update(
            update_id=1,
            text="/del",
            user_id=admin_id,
            chat_type="private",
            chat_id=admin_id,
            username="admin",
            first_name="Admin",
            reply_to=_reply_payload(message_id=500),
        ),
    )
    events = _events(services)
    assert events[-1]["type"] == "media.removed"
    assert events[-1]["data"] == {
        "id": first.public_id,
        "reason": "admin",
        "by": {"tg_id": admin_id, "name": "Admin"},
    }
    assert services.td.get_media_by_public_id("m_del1") is None

    await dp.feed_update(
        bot,
        _update(
            update_id=2,
            text="/ban @author",
            user_id=admin_id,
            chat_type="private",
            chat_id=admin_id,
            username="admin",
            first_name="Admin",
        ),
    )
    assert services.users.get(555).is_blacklisted is True
    assert services.blacklist.matches("author") is True
    events = _events(services)
    assert events[-1]["type"] == "media.removed"
    assert events[-1]["data"]["id"] == second.public_id
    assert events[-1]["data"]["reason"] == "ban"

    seq_before = services.td.get_seq_head()
    await dp.feed_update(
        bot,
        _update(
            update_id=3,
            text="/unban @author",
            user_id=admin_id,
            chat_type="private",
            chat_id=admin_id,
            username="admin",
            first_name="Admin",
        ),
    )
    assert services.users.get(555).is_blacklisted is False
    assert services.blacklist.matches("author") is False
    assert services.td.get_seq_head() == seq_before

    await dp.feed_update(
        bot,
        _update(
            update_id=4,
            text="/status",
            user_id=admin_id,
            chat_type="private",
            chat_id=admin_id,
            username="admin",
            first_name="Admin",
        ),
    )
    assert _sent_texts(session)[-1] == "экран не на связи"

    services.td.update_status(
        {"fps": 60, "scene": "liquid_metal", "queue": 3}
    )
    await dp.feed_update(
        bot,
        _update(
            update_id=5,
            text="/status",
            user_id=admin_id,
            chat_type="private",
            chat_id=admin_id,
            username="admin",
            first_name="Admin",
        ),
    )
    last_text = _sent_texts(session)[-1]
    assert "liquid_metal" in last_text
    assert "60" in last_text
    assert "3" in last_text
    assert "не на связи" not in last_text


@pytest.mark.asyncio
async def test_admin_commands_ignored_for_non_admin(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _ctx(db, admin_id)
    _plugin, dp = _plugin_dispatcher(ctx)
    services = ctx.services

    await dp.feed_update(
        bot,
        _update(
            update_id=1,
            text="/status",
            user_id=1234,
            chat_type="private",
            chat_id=1234,
            username="nobody",
        ),
    )
    await dp.feed_update(
        bot,
        _update(
            update_id=2,
            text="/del",
            user_id=1234,
            reply_to=_reply_payload(message_id=500),
        ),
    )
    assert _events(services) == []
    assert _sent_texts(session) == []


@pytest.mark.asyncio
async def test_admin_id_without_flag_is_denied_until_flag_set(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    ctx = _ctx(db, admin_id)
    _plugin, dp = _plugin_dispatcher(ctx)
    services = ctx.services
    services.users.update_user(admin_id, is_admin=False)

    await dp.feed_update(
        bot,
        _update(
            update_id=1,
            text="/black",
            user_id=admin_id,
            chat_type="private",
            chat_id=admin_id,
            username="owner",
            first_name="Owner",
        ),
    )
    assert services.td.get_state()["blackout"] is False
    assert _events(services) == []

    services.users.update_user(admin_id, is_admin=True)
    await dp.feed_update(
        bot,
        _update(
            update_id=2,
            text="/black",
            user_id=admin_id,
            chat_type="private",
            chat_id=admin_id,
            username="owner",
            first_name="Owner",
        ),
    )
    assert services.td.get_state()["blackout"] is True
    assert _sent_texts(session) or _events(services)


@pytest.mark.asyncio
async def test_td_media_shown_scheduler_sets_reaction(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    _add_media(db, "m_shown", message_id=500)
    assert services.td.record_media_shown("m_shown") is True

    processed = await process_td_media_shown(bot, services)
    assert processed == 1
    reactions = [
        req for req in session.requests
        if req.api_method == "setMessageReaction"
    ]
    assert len(reactions) == 1
    method = reactions[0].method
    assert method.chat_id == -100
    assert method.message_id == 500
    assert method.reaction[0].emoji == "🔥"
    job = services.outbox.get_by_dedup("td:shown:m_shown")
    assert job.status == "done"


@pytest.mark.asyncio
async def test_td_media_shown_scheduler_missing_payload_permanent(
    db, admin_id
):
    services = build_services(db)
    services.outbox.enqueue(
        kind="td_media_shown",
        dedup_key="td:shown:missing",
        payload={
            "media_id": "missing",
            "chat_id": -100,
            "message_id": 999,
        },
    )

    class FlakyBot:
        async def set_message_reaction(self, **kwargs):
            raise RuntimeError("message not found")

    processed = await process_td_media_shown(FlakyBot(), services)
    assert processed == 1
    job = services.outbox.get_by_dedup("td:shown:missing")
    assert job.status == "done"


@pytest.mark.asyncio
async def test_chat_line_emits_plain_group_text(db, bot_and_session, admin_id):
    bot, _session = bot_and_session
    ctx = _ctx(db, admin_id)
    _plugin, dp = _plugin_dispatcher(ctx)

    await dp.feed_update(
        bot,
        _update(update_id=1, text="  диджей\nсделай   погромче ", user_id=1),
    )

    events = _events(ctx.services)
    assert [e["data"]["name"] for e in events] == ["line"]
    assert events[0]["type"] == "command"
    assert events[0]["data"]["args"] == {
        "text": "диджей сделай погромче",
        "message_id": 1,
    }
    assert events[0]["data"]["author"]["tg_id"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "я",
        "а" * 81,
        "/unknown привет",
        "смотри https://example.com/x",
        "заходи на example.com",
        "привет @sanya",
        "звони +7 777 123 45 67",
        "код 48213",
    ],
)
async def test_chat_line_skips_unsafe_text(db, bot_and_session, admin_id, text):
    bot, _session = bot_and_session
    ctx = _ctx(db, admin_id)
    _plugin, dp = _plugin_dispatcher(ctx)

    await dp.feed_update(bot, _update(update_id=1, text=text, user_id=1))

    assert _events(ctx.services) == []


@pytest.mark.asyncio
async def test_chat_line_private_forwarded_and_bots_ignored(
    db, bot_and_session, admin_id
):
    bot, _session = bot_and_session
    ctx = _ctx(db, admin_id)
    _plugin, dp = _plugin_dispatcher(ctx)

    await dp.feed_update(
        bot, _update(update_id=1, text="привет", chat_type="private", chat_id=1)
    )
    for update_id, patch in (
        (
            2,
            {
                "forward_origin": {
                    "type": "hidden_user",
                    "date": 0,
                    "sender_user_name": "x",
                }
            },
        ),
        (3, {"from": {"id": 9, "is_bot": True, "first_name": "Bot"}}),
    ):
        raw = _update(update_id=update_id, text="привет").model_dump(
            mode="json", by_alias=True, exclude_unset=True
        )
        raw["message"].update(patch)
        raw["message"]["date"] = 0
        await dp.feed_update(bot, Update.model_validate(raw))

    assert _events(ctx.services) == []


@pytest.mark.asyncio
async def test_chat_line_limits_do_not_affect_commands(
    db, bot_and_session, admin_id
):
    bot, _session = bot_and_session
    ctx = _ctx(db, admin_id)
    plugin, dp = _plugin_dispatcher(ctx)

    for update_id, text, user_id in (
        (1, "первое", 1),
        (2, "сразу второе", 1),
        (3, "другой человек", 2),
        (4, "/boom", 1),
    ):
        await dp.feed_update(
            bot, _update(update_id=update_id, text=text, user_id=user_id)
        )
    names = [e["data"]["name"] for e in _events(ctx.services)]
    assert names == ["line", "line", "boom"]

    plugin._line_last.clear()
    await dp.feed_update(bot, _update(update_id=5, text="третье", user_id=1))
    assert len(_events(ctx.services)) == 4


@pytest.mark.asyncio
async def test_chat_line_respects_switches_and_bans(
    db, bot_and_session, admin_id
):
    bot, _session = bot_and_session
    ctx = _ctx(db, admin_id)
    _plugin, dp = _plugin_dispatcher(ctx)
    services = ctx.services
    by = {"tg_id": admin_id, "name": "Admin"}

    services.td.apply_control("chat_media", False, by)
    before = len(_events(services))
    await dp.feed_update(bot, _update(update_id=1, text="привет", user_id=1))
    assert len(_events(services)) == before

    services.td.apply_control("chat_media", True, by)
    services.td.ban_author("guest", by)
    before = len(_events(services))
    await dp.feed_update(bot, _update(update_id=2, text="привет", user_id=1))
    assert len(_events(services)) == before


@pytest.mark.asyncio
async def test_chat_line_never_swallows_text(db, bot_and_session, admin_id):
    bot, _session = bot_and_session
    ctx = _ctx(db, admin_id)
    plugin = Plugin(ctx)
    router = Router(name="td_test")
    plugin.register_group(router)
    seen: list[str] = []

    async def _later(message) -> None:
        seen.append(message.text)

    router.message.register(_later)
    dp = Dispatcher()
    dp.include_router(router)

    await dp.feed_update(bot, _update(update_id=1, text="привет", user_id=1))
    await dp.feed_update(bot, _update(update_id=2, text="код 48213", user_id=1))

    assert seen == ["привет", "код 48213"]
    assert len(_events(ctx.services)) == 1
