from __future__ import annotations

import time

import pytest
from aiogram import Dispatcher, Router
from aiogram.enums import ChatType
from aiogram.methods import AnswerCallbackQuery, EditMessageReplyMarkup, EditMessageText, SendMessage
from aiogram.types import Update

from bot.config import Config
from bot.context import BotContext
from bot.integrations.spotify_client import SpotifyTrack
from bot.plugins.system.tracks.plugin import Plugin
from core.context import build_services


class FakeSpotify:
    def __init__(self, tracks: list[SpotifyTrack]):
        self.tracks = tracks
        self.search_calls = 0

    def is_configured(self) -> bool:
        return True

    def search_tracks(self, query: str, *, limit: int = 5):
        self.search_calls += 1
        return list(self.tracks[:limit])

    def get_track(self, spotify_id: str):
        for track in self.tracks:
            if track.spotify_id == spotify_id:
                return track
        raise ValueError("not found")


def _message_update(
    update_id: int, user_id: int, chat_id: int, text: str
) -> Update:
    return Update.model_validate(
        {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "date": 0,
                "chat": {"id": chat_id, "type": ChatType.PRIVATE.value},
                "from": {
                    "id": user_id,
                    "is_bot": False,
                    "first_name": "User",
                    "username": "user",
                },
                "text": text,
            },
        }
    )


def _callback_update(
    update_id: int,
    user_id: int,
    chat_id: int,
    message_id: int,
    data: str,
) -> Update:
    return Update.model_validate(
        {
            "update_id": update_id,
            "callback_query": {
                "id": str(update_id),
                "from": {
                    "id": user_id,
                    "is_bot": False,
                    "first_name": "User",
                    "username": "user",
                },
                "message": {
                    "message_id": message_id,
                    "date": 0,
                    "chat": {"id": chat_id, "type": ChatType.PRIVATE.value},
                    "text": "card",
                },
                "chat_instance": "",
                "data": data,
            },
        }
    )


def _setup(services, admin_id: int, fake_spotify):
    if not services.users.exists(admin_id):
        services.users.create_user(
            user_id=admin_id,
            username="admin",
            first_name="Admin",
            last_name=None,
            is_admin=True,
            is_blacklisted=False,
        )
    ctx = BotContext(
        services=services,
        config=Config(bot_token="42:TEST", admin_id=admin_id),
    )
    plugin = Plugin(ctx)
    plugin._spotify = fake_spotify
    dp = Dispatcher()
    router = Router()
    plugin.register_user(router)
    dp.include_router(router)
    return dp


def _last_sent_message_id(session, chat_id: int) -> int:
    for index in range(len(session.requests) - 1, -1, -1):
        request = session.requests[index]
        if isinstance(request.method, SendMessage) and request.method.chat_id == chat_id:
            return index + 1
    raise AssertionError("No SendMessage found")


def _buttons(markup) -> list:
    if markup is None:
        return []
    return [button for row in markup.inline_keyboard for button in row]


@pytest.mark.asyncio
async def test_track_search_pick_confirm_edits_single_card_and_escapes_html(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    fake = FakeSpotify(
        [
            SpotifyTrack(
                spotify_id="id1",
                name="Rock & <Roll>",
                artist="AC/DC",
                url="https://open.spotify.com/track/id1",
                duration_ms=200000,
            ),
            SpotifyTrack(
                spotify_id="id2",
                name="Other",
                artist="Artist",
                url=None,
                duration_ms=150000,
            ),
        ]
    )
    dp = _setup(services, admin_id, fake)

    await dp.feed_update(bot, _message_update(1, 300, 300, "/track"))
    prompt_id = _last_sent_message_id(session, 300)
    prompt_req = session.requests[prompt_id - 1].method
    assert isinstance(prompt_req, SendMessage)
    assert "Отправьте ссылку Spotify" in prompt_req.text

    await dp.feed_update(bot, _message_update(2, 300, 300, "acdc"))
    assert fake.search_calls == 1
    edit = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert edit.message_id == prompt_id
    assert "Нашёл варианты" in edit.text
    assert "Rock &amp; &lt;Roll&gt;" in edit.text
    assert "3:20" in edit.text
    pick_buttons = [
        b
        for b in _buttons(edit.reply_markup)
        if (b.callback_data or "").startswith("track:pick:")
    ]
    assert len(pick_buttons) == 2

    token = pick_buttons[0].callback_data.split(":")[2]
    await dp.feed_update(
        bot,
        _callback_update(
            3, 300, 300, prompt_id, f"track:pick:{token}:0"
        ),
    )
    edit = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert edit.message_id == prompt_id
    assert "Проверьте трек" in edit.text
    assert "Rock &amp; &lt;Roll&gt;" in edit.text
    confirm_button = next(
        b
        for b in _buttons(edit.reply_markup)
        if b.callback_data == f"track:add:{token}"
    )
    assert confirm_button.style == "success"

    await dp.feed_update(
        bot,
        _callback_update(4, 300, 300, prompt_id, confirm_button.callback_data),
    )
    assert services.tracks.count_by_user(300) == 1
    row = services.tracks.get_user_track(300, "id1")
    assert row is not None and row.name == "Rock & <Roll>"
    edit = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert edit.message_id == prompt_id
    assert "Готово" in edit.text
    assert "Rock &amp; &lt;Roll&gt;" in edit.text
    assert any(
        b.callback_data == "tracks:my"
        for b in _buttons(edit.reply_markup)
    )


@pytest.mark.asyncio
async def test_stale_track_callback_removes_keyboard_without_adding(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    fake = FakeSpotify(
        [
            SpotifyTrack(
                spotify_id="id1",
                name="Song",
                artist="Artist",
                url=None,
            )
        ]
    )
    dp = _setup(services, admin_id, fake)

    await dp.feed_update(bot, _message_update(10, 301, 301, "/track song"))
    card_id = _last_sent_message_id(session, 301)
    before = len(session.requests)
    await dp.feed_update(
        bot,
        _callback_update(
            11, 301, 301, card_id, "track:pick:deadbeef:0"
        ),
    )
    new_requests = session.requests[before:]
    assert any(
        isinstance(r.method, EditMessageReplyMarkup) for r in new_requests
    )
    answers = [
        r.method
        for r in new_requests
        if isinstance(r.method, AnswerCallbackQuery)
    ]
    assert answers and "устарела" in (answers[-1].text or "")
    assert answers[-1].show_alert is True
    assert services.tracks.count_by_user(301) == 0


@pytest.mark.asyncio
async def test_track_limit_checked_before_spotify_search(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    services.settings.set_max_tracks_per_user(1)
    services.tracks.add_track(
        spotify_id="own",
        name="Own",
        artist="Artist",
        url=None,
        added_by=302,
    )
    fake = FakeSpotify(
        [SpotifyTrack("new", "New", "Artist", None)]
    )
    dp = _setup(services, admin_id, fake)

    await dp.feed_update(bot, _message_update(12, 302, 302, "/track new song"))
    assert fake.search_calls == 0
    text = [
        r.method.text
        for r in session.requests
        if isinstance(r.method, SendMessage)
    ][-1]
    assert "Лимит треков: 1" in text


@pytest.mark.asyncio
async def test_my_tracks_pagination_confirm_delete_and_closed_state(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    services.settings.set_max_tracks_per_user(0)
    for i in range(6):
        services.tracks.add_track(
            spotify_id=f"t{i}",
            name=f"Track & {i}",
            artist="Artist",
            url=f"https://open.spotify.com/track/t{i}",
            added_by=303,
        )
    fake = FakeSpotify([])
    dp = _setup(services, admin_id, fake)

    await dp.feed_update(bot, _message_update(20, 303, 303, "/mytracks"))
    card_id = _last_sent_message_id(session, 303)
    first = session.requests[card_id - 1].method
    assert isinstance(first, SendMessage)
    assert "Страница 1 из 2" in first.text
    assert "Без лимита" in first.text
    assert "Track &amp; 5" in first.text
    delete_buttons = [
        b
        for b in _buttons(first.reply_markup)
        if (b.callback_data or "").startswith("track:delask:")
    ]
    assert len(delete_buttons) == 5

    await dp.feed_update(
        bot,
        _callback_update(21, 303, 303, card_id, "tracks:my:1"),
    )
    second = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert second.message_id == card_id
    assert "Страница 2 из 2" in second.text
    assert "Track &amp; 0" in second.text
    page2_delete = [
        b
        for b in _buttons(second.reply_markup)
        if (b.callback_data or "").startswith("track:delask:")
    ]
    assert len(page2_delete) == 1

    await dp.feed_update(
        bot,
        _callback_update(
            22, 303, 303, card_id, page2_delete[0].callback_data
        ),
    )
    ask = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert "Удалить этот трек?" in ask.text
    confirm = next(
        b
        for b in _buttons(ask.reply_markup)
        if (b.callback_data or "").startswith("track:delok:")
    )
    await dp.feed_update(
        bot,
        _callback_update(23, 303, 303, card_id, confirm.callback_data),
    )
    assert services.tracks.count_by_user(303) == 5
    after = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    assert "всего: 5" in after.text
    assert "Страница" not in after.text

    services.settings.set_tracks_close(int(time.time()) - 10)
    await dp.feed_update(bot, _message_update(24, 303, 303, "/mytracks"))
    closed_id = _last_sent_message_id(session, 303)
    closed_msg = session.requests[closed_id - 1].method
    assert "Список закрыт" in closed_msg.text
    closed_callbacks = [
        b.callback_data for b in _buttons(closed_msg.reply_markup)
    ]
    assert not any(
        (cb or "").startswith(("track:delask:", "tracks:menu"))
        for cb in closed_callbacks
    )

    before = len(session.requests)
    await dp.feed_update(
        bot,
        _callback_update(
            25, 303, 303, closed_id, page2_delete[0].callback_data
        ),
    )
    assert services.tracks.count_by_user(303) == 5
    answers = [
        r.method
        for r in session.requests[before:]
        if isinstance(r.method, AnswerCallbackQuery)
    ]
    assert answers and "Закрыто" in (answers[-1].text or "")


@pytest.mark.asyncio
async def test_too_long_candidate_shows_error_without_confirmation(
    db, bot_and_session, admin_id
):
    bot, session = bot_and_session
    services = build_services(db)
    fake = FakeSpotify(
        [
            SpotifyTrack(
                spotify_id="too-long",
                name="Long Song",
                artist="Artist",
                url="https://open.spotify.com/track/too-long",
                duration_ms=271000,
            )
        ]
    )
    dp = _setup(services, admin_id, fake)

    await dp.feed_update(bot, _message_update(1, 300, 300, "/track"))
    prompt_id = _last_sent_message_id(session, 300)
    await dp.feed_update(bot, _message_update(2, 300, 300, "long song"))
    edit = [
        r.method for r in session.requests if isinstance(r.method, EditMessageText)
    ][-1]
    pick_button = next(
        b
        for b in _buttons(edit.reply_markup)
        if (b.callback_data or "").startswith("track:pick:")
    )
    token = pick_button.callback_data.split(":")[2]
    before = len(session.requests)

    await dp.feed_update(
        bot,
        _callback_update(
            3, 300, 300, prompt_id, f"track:pick:{token}:0"
        ),
    )

    new_requests = session.requests[before:]
    edits = [
        r.method
        for r in new_requests
        if isinstance(r.method, EditMessageText)
    ]
    assert edits
    text = edits[-1].text
    assert edits[-1].message_id == prompt_id
    assert "Трек слишком длинный" in text
    assert "4:31" in text
    assert "4:30" in text
    assert "Проверьте трек" not in text
    buttons = _buttons(edits[-1].reply_markup)
    assert not any(
        (b.callback_data or "").startswith("track:add:") for b in buttons
    )
    assert any(b.callback_data == "tracks:menu" for b in buttons)
    alerts = [
        r.method
        for r in new_requests
        if isinstance(r.method, AnswerCallbackQuery)
    ]
    assert any(
        a.show_alert and "слишком длинный" in (a.text or "")
        for a in alerts
    )
    assert services.tracks.count_by_user(300) == 0
