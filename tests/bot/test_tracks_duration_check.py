from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.plugins.system.tracks import tracks_duration_check as duration_module
from core.constants import DEFAULT_MAX_TRACK_DURATION_MS
from core.context import build_services


class _FakeSpotify:
    def __init__(self, durations: dict[str, int]):
        self.durations = durations

    def is_configured(self) -> bool:
        return True

    def get_track(self, spotify_id: str):
        return SimpleNamespace(duration_ms=self.durations[spotify_id])


@pytest.mark.asyncio
async def test_duration_check_removes_only_tracks_over_limit(db):
    services = build_services(db)
    services.users.create_user(
        user_id=101,
        username="alice",
        first_name="Alice",
        last_name=None,
        is_admin=False,
        is_blacklisted=False,
    )
    services.tracks.create_track(
        spotify_id="short",
        name="Short",
        artist="Artist",
        url=None,
        added_by=101,
    )
    services.tracks.create_track(
        spotify_id="long",
        name="Long",
        artist="Artist",
        url=None,
        added_by=101,
    )
    spotify = _FakeSpotify({"short": 270000, "long": 271000})
    bot = AsyncMock()

    await duration_module._check_track_durations(
        bot, services.tracks, spotify, max_duration_ms=270000
    )

    remaining = services.tracks.list_all()
    assert [row.spotify_id for row in remaining] == ["short"]
    bot.send_message.assert_awaited_once()
    chat_id = bot.send_message.await_args.args[0]
    text = bot.send_message.await_args.args[1]
    assert chat_id == 101
    assert "4:31" in text
    assert "4:30" in text


@pytest.mark.asyncio
async def test_duration_startup_check_uses_configured_limit_and_returns_once(
    db, monkeypatch
):
    assert DEFAULT_MAX_TRACK_DURATION_MS == 270000
    services = build_services(db)
    services.settings.set_max_track_duration_ms(60000)
    calls: list[int | None] = []

    async def _fake_check(bot, tracks_repo, spotify, *, max_duration_ms=None):
        calls.append(max_duration_ms)

    monkeypatch.setattr(
        duration_module, "_check_track_durations", _fake_check
    )

    await duration_module.run_tracks_duration_check_scheduler(
        AsyncMock(),
        services.tracks,
        _FakeSpotify({}),
        settings=services.settings,
    )
    assert calls == [60000]
