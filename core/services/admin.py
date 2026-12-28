from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlalchemy import func, select

from core.constants import DEFAULT_MAX_TRACK_DURATION_MS
from core.db import Db
from core.models import Chat, SpotifyTrack, User
from core.services.settings import SettingsService, TrackSettings
from core.services.td import display_name


@dataclass(frozen=True)
class AdminOverview:
    user_count: int
    group_count: int
    allow_new_users: bool
    guest_features_enabled: bool
    settings_available: bool
    track_settings: TrackSettings


@dataclass(frozen=True)
class AdminTrackItem:
    id: int
    spotify_id: str
    name: str
    artist: str
    url: Optional[str]
    added_by: int
    added_at: Optional[datetime]
    author_username: Optional[str]
    author_first_name: Optional[str]
    author_last_name: Optional[str]
    author_label: str


@dataclass(frozen=True)
class AdminTrackPage:
    items: list[AdminTrackItem]
    total: int


def _author_label(
    user_id: int,
    username: Optional[str],
    first_name: Optional[str],
    last_name: Optional[str],
) -> str:
    name_parts: list[str] = []
    for part in (first_name, last_name):
        text = str(part or "").strip()
        if text:
            name_parts.append(text)
    full_name = " ".join(name_parts)
    uname = (username or "").strip().lstrip("@")
    if uname and full_name:
        return f"@{uname} ({full_name})"
    if uname:
        return f"@{uname}"
    return display_name(first_name, last_name, username, user_id)


class AdminService:
    def __init__(self, db: Db, settings: Optional[SettingsService] = None):
        self.db = db
        self.settings = settings

    def overview(
        self,
        *,
        fallback_max_tracks: int = 0,
        now_ts: Optional[int] = None,
    ) -> AdminOverview:
        with self.db.session() as s:
            user_count = int(
                s.scalar(select(func.count()).select_from(User)) or 0
            )
            group_count = int(
                s.scalar(
                    select(func.count())
                    .select_from(Chat)
                    .where(Chat.type.in_(["group", "supergroup"]))
                )
                or 0
            )
        settings = self.settings
        if settings is None:
            track_settings = TrackSettings(
                max_tracks_per_user=int(fallback_max_tracks),
                max_track_duration_ms=int(DEFAULT_MAX_TRACK_DURATION_MS),
                tracks_close_at_ts=None,
                tracks_closed=False,
            )
            return AdminOverview(
                user_count=user_count,
                group_count=group_count,
                allow_new_users=True,
                guest_features_enabled=True,
                settings_available=False,
                track_settings=track_settings,
            )
        raw_allow = settings.get("allow_new_users", "1")
        allow_new = str(raw_allow or "1") == "1"
        guest_features = settings.is_guest_features_enabled()
        track_settings = settings.get_track_settings(
            fallback_max_tracks=fallback_max_tracks,
            now_ts=now_ts if now_ts is not None else int(time.time()),
        )
        return AdminOverview(
            user_count=user_count,
            group_count=group_count,
            allow_new_users=allow_new,
            guest_features_enabled=guest_features,
            settings_available=True,
            track_settings=track_settings,
        )

    def list_tracks(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        order: str = "asc",
    ) -> AdminTrackPage:
        limit_value = max(1, min(int(limit), 10000))
        offset_value = max(0, int(offset))
        order_value = str(order or "asc").strip().lower()
        if order_value == "desc":
            ordering = (
                SpotifyTrack.added_at.desc(),
                SpotifyTrack.id.desc(),
            )
        else:
            ordering = (
                SpotifyTrack.added_at.asc(),
                SpotifyTrack.id.asc(),
            )
        with self.db.session() as s:
            total = int(
                s.scalar(
                    select(func.count()).select_from(SpotifyTrack)
                )
                or 0
            )
            stmt = (
                select(SpotifyTrack, User)
                .outerjoin(User, User.id == SpotifyTrack.added_by)
                .order_by(*ordering)
                .limit(limit_value)
                .offset(offset_value)
            )
            items: list[AdminTrackItem] = []
            for track, user in s.execute(stmt):
                added_by = int(track.added_by)
                username = user.username if user is not None else None
                first_name = user.first_name if user is not None else None
                last_name = user.last_name if user is not None else None
                items.append(
                    AdminTrackItem(
                        id=int(track.id),
                        spotify_id=track.spotify_id,
                        name=track.name,
                        artist=track.artist,
                        url=track.url,
                        added_by=added_by,
                        added_at=track.added_at,
                        author_username=username,
                        author_first_name=first_name,
                        author_last_name=last_name,
                        author_label=_author_label(
                            added_by, username, first_name, last_name
                        ),
                    )
                )
        return AdminTrackPage(items=items, total=total)


__all__ = [
    "AdminOverview",
    "AdminService",
    "AdminTrackItem",
    "AdminTrackPage",
]
