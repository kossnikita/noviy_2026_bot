from __future__ import annotations

import time
from datetime import datetime

from core.context import build_services
from core.models import SpotifyTrack
from core.services import TrackSettingsPatch


def test_admin_overview_uses_settings_and_counts(db):
    services = build_services(db)
    services.users.create_user(
        user_id=1,
        username="admin",
        first_name="Admin",
        last_name=None,
        is_admin=True,
        is_blacklisted=False,
    )
    services.users.create_user(
        user_id=2,
        username="guest",
        first_name="Guest",
        last_name=None,
        is_admin=False,
        is_blacklisted=False,
    )
    services.chats.upsert_chat(10, "group", "G1")
    services.chats.upsert_chat(20, "supergroup", "G2")
    services.chats.upsert_chat(30, "private", None)
    services.settings.set("allow_new_users", "0")
    services.settings.set("guest_features_enabled", "1")
    now_ts = int(time.time())
    close_ts = now_ts + 3600
    services.settings.apply_track_settings(
        TrackSettingsPatch(
            max_tracks_per_user=3,
            max_track_duration_ms=240000,
            tracks_close_at_ts=close_ts,
        ),
        now_ts=now_ts,
    )

    overview = services.admin.overview(
        fallback_max_tracks=99, now_ts=now_ts
    )
    assert overview.user_count == 2
    assert overview.group_count == 2
    assert overview.allow_new_users is False
    assert overview.guest_features_enabled is True
    assert overview.settings_available is True
    assert overview.track_settings.max_tracks_per_user == 3
    assert overview.track_settings.max_track_duration_ms == 240000
    assert overview.track_settings.tracks_close_at_ts == close_ts
    assert overview.track_settings.tracks_closed is False


def test_admin_list_tracks_order_pagination_and_author_labels(db):
    services = build_services(db)
    services.users.create_user(
        user_id=101,
        username="alice",
        first_name="Alice",
        last_name="Smith",
        is_admin=False,
        is_blacklisted=False,
    )
    services.users.create_user(
        user_id=102,
        username=None,
        first_name="Bob",
        last_name=None,
        is_admin=False,
        is_blacklisted=False,
    )
    for index, added_by in enumerate((101, 102, 999), start=1):
        services.tracks.create_track(
            spotify_id=f"sp-{index}",
            name=f"Song {index}",
            artist=f"Artist {index}",
            url=f"https://open.spotify.com/track/sp-{index}",
            added_by=added_by,
        )
    with db.session() as s:
        rows = {row.spotify_id: row for row in s.query(SpotifyTrack)}
        rows["sp-1"].added_at = datetime(2026, 1, 1, 10, 0, 0)
        rows["sp-2"].added_at = datetime(2026, 1, 2, 10, 0, 0)
        rows["sp-3"].added_at = datetime(2026, 1, 3, 10, 0, 0)
        s.commit()

    page = services.admin.list_tracks(limit=2, offset=0, order="desc")
    assert page.total == 3
    assert [item.spotify_id for item in page.items] == ["sp-3", "sp-2"]
    assert page.items[0].author_label == "ID 999"
    assert page.items[1].author_label == "Bob"

    page_asc = services.admin.list_tracks(limit=10, offset=0, order="asc")
    assert [item.spotify_id for item in page_asc.items] == [
        "sp-1",
        "sp-2",
        "sp-3",
    ]
    assert page_asc.items[0].author_label == "@alice (Alice Smith)"
    assert page_asc.items[0].author_username == "alice"
    assert page_asc.items[0].author_first_name == "Alice"
    assert page_asc.items[0].author_last_name == "Smith"

    page_offset = services.admin.list_tracks(
        limit=1, offset=1, order="asc"
    )
    assert [item.spotify_id for item in page_offset.items] == ["sp-2"]
