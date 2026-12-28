from __future__ import annotations

import asyncio
import threading

import pytest

from core.context import build_services


async def _join_broadcast_queue(player) -> None:
    queue = player._hub.queue
    assert queue is not None
    await queue.join()


class FakeWS:
    def __init__(self):
        self.messages = []

    async def send_json(self, payload):
        self.messages.append(payload)


class SlowWS:
    def __init__(self):
        self.messages = []

    async def send_json(self, payload):
        await asyncio.sleep(10)
        self.messages.append(payload)


class DeadWS:
    async def send_json(self, payload):
        raise RuntimeError("dead")


def _seed_tracks(services):
    for sid in ("track_a", "track_b", "track_c"):
        services.tracks.add_track(
            spotify_id=sid,
            name=sid,
            artist="Artist",
            url=None,
            added_by=1,
        )


@pytest.mark.asyncio
async def test_player_parallel_commands_broadcast_ordered_versions(file_db):
    services = build_services(file_db)
    _seed_tracks(services)
    player = services.player
    await player.start()
    try:
        ws = FakeWS()
        initial = await player.connect_client(ws)
        assert initial["type"] == "state"
        assert len(initial["playlist"]) == 3
        ws.messages.clear()

        results = await asyncio.gather(
            player.play(),
            player.next(),
            player.pause(),
            player.prev(),
            player.next(),
        )
        assert all(r["type"] == "state" for r in results)
        await _join_broadcast_queue(player)

        states = [m for m in ws.messages if m["type"] == "state"]
        assert states
        versions = [m["version"] for m in states]
        assert versions == sorted(versions)
        assert len(versions) == len(set(versions))
        final = states[-1]
        assert final["index"] is not None
        assert 0 <= int(final["index"]) < len(final["playlist"])
    finally:
        await player.stop()


@pytest.mark.asyncio
async def test_player_broadcast_removes_slow_and_dead_clients_only(file_db):
    services = build_services(file_db)
    player = services.player
    player._hub.send_timeout_s = 0.05
    await player.start()
    try:
        fast = FakeWS()
        slow = SlowWS()
        dead = DeadWS()
        player._hub.clients.update({fast, slow, dead})

        await player.broadcast_slot_win(
            {"id": 1, "user_id": 2, "prize": {"name": "p", "title": "P"}}
        )
        await _join_broadcast_queue(player)

        assert fast.messages
        assert fast.messages[-1]["type"] == "slot_win"
        assert fast in player._hub.clients
        assert slow not in player._hub.clients
        assert dead not in player._hub.clients
    finally:
        await player.stop()


@pytest.mark.asyncio
async def test_player_spotify_sync_repeats_when_playlist_changes_mid_sync(file_db):
    services = build_services(file_db)
    services.tracks.add_track(
        spotify_id="a",
        name="A",
        artist="Artist",
        url=None,
        added_by=1,
    )
    player = services.player

    started = threading.Event()
    release = threading.Event()
    calls: list[list[str]] = []

    class FakeSpotify:
        def get_or_create_playlist(self, token):
            return "spotify-playlist-1"

        def replace_playlist_tracks(self, token, playlist_id, ids):
            calls.append(list(ids))
            if len(calls) == 1:
                started.set()
                release.wait(timeout=5)

    player._spotify_coordinator.token_getter = lambda: "token"
    player._spotify_coordinator.module = FakeSpotify()
    await player.start()
    try:
        sync_task = asyncio.create_task(player.sync())
        for _ in range(200):
            if started.is_set():
                break
            await asyncio.sleep(0.01)
        assert started.is_set()

        await asyncio.to_thread(
            services.tracks.add_track,
            spotify_id="b",
            name="B",
            artist="Artist",
            url=None,
            added_by=1,
        )
        for _ in range(200):
            async with player._state_lock:
                ids = [t["spotify_id"] for t in player._state.playlist]
            if "b" in ids:
                break
            await asyncio.sleep(0.01)

        release.set()
        result = await asyncio.wait_for(sync_task, timeout=5)
        assert result["synced"] is True
        assert len(calls) >= 2
        assert calls[-1] == ["a", "b"]
    finally:
        release.set()
        await player.stop()


@pytest.mark.asyncio
async def test_player_reconcile_preserves_current_track_by_spotify_id(file_db):
    services = build_services(file_db)
    for sid in ("a", "b", "c"):
        services.tracks.add_track(
            spotify_id=sid,
            name=sid,
            artist="Artist",
            url=None,
            added_by=1,
        )
    player = services.player
    await player.start()
    try:
        ws = FakeWS()
        await player.connect_client(ws)
        await player.ws_command("set_index", {"index": 1})
        await _join_broadcast_queue(player)
        async with player._state_lock:
            assert player._state.playlist[player._state.index]["spotify_id"] == "b"

        # Remove a track before current one; index must adjust to keep "b".
        await asyncio.to_thread(services.tracks.delete_track_for_user, 1, "a")
        for _ in range(100):
            async with player._state_lock:
                ids = [t["spotify_id"] for t in player._state.playlist]
            if ids == ["b", "c"]:
                break
            await asyncio.sleep(0.01)
        async with player._state_lock:
            assert [t["spotify_id"] for t in player._state.playlist] == ["b", "c"]
            assert player._state.index == 0
            assert player._state.playlist[player._state.index]["spotify_id"] == "b"
    finally:
        await player.stop()


@pytest.mark.asyncio
async def test_player_loads_tracks_and_syncs_on_create_playlist_after_restart(
    file_db,
):
    services = build_services(file_db)
    _seed_tracks(services)
    player = services.player
    calls: list[list[str]] = []

    class FakeSpotify:
        def get_or_create_playlist(self, token):
            return "playlist-1"

        def replace_playlist_tracks(self, token, playlist_id, ids):
            calls.append(list(ids))

    player._spotify_coordinator.token_getter = lambda: "token"
    player._spotify_coordinator.module = FakeSpotify()
    await player.start()
    try:
        async with player._state_lock:
            assert len(player._state.playlist) == 3

        await player.create_playlist()
        assert player._background_sync_task is not None
        await asyncio.wait_for(player._background_sync_task, timeout=5)

        assert len(calls) == 1
        assert sorted(calls[0]) == ["track_a", "track_b", "track_c"]
    finally:
        await player.stop()


@pytest.mark.asyncio
async def test_player_supports_async_spotify_module(file_db):
    services = build_services(file_db)
    services.tracks.add_track(
        spotify_id="a",
        name="A",
        artist="Artist",
        url=None,
        added_by=1,
    )
    player = services.player
    calls: dict[str, list] = {"replace": [], "pause": []}

    class AsyncSpotify:
        async def get_or_create_playlist(self, token):
            return "async-playlist"

        async def replace_playlist_tracks(self, token, playlist_id, ids):
            calls["replace"].append((playlist_id, list(ids)))

        async def pause_playback(self, token):
            calls["pause"].append(token)

    player._spotify_coordinator.token_getter = lambda: "token"
    player._spotify_coordinator.module = AsyncSpotify()
    await player.start()
    try:
        result = await player.sync()
        assert result["synced"] is True
        assert calls["replace"] == [("async-playlist", ["a"])]
        await player.pause()
        assert calls["pause"] == ["token"]
    finally:
        await player.stop()
