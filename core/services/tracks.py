from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.constants import LockKey, SettingKey
from core.db import Db
from core.errors import ServiceError
from core.models import SpotifyTrack
from core.services.common import parse_int, setting_value
from core.sqlutil import insert_and_return_scalar

logger = logging.getLogger("core.services.tracks")

# ---------------------------------------------------------------------------
# Spotify tracks
# ---------------------------------------------------------------------------


@dataclass
class TrackRecord:
    id: int
    spotify_id: str
    name: str
    artist: str
    url: Optional[str]
    added_by: int
    added_at: Optional[datetime]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": int(self.id),
            "spotify_id": self.spotify_id,
            "name": self.name,
            "artist": self.artist,
            "url": self.url,
            "added_by": int(self.added_by),
            "added_at": self.added_at.isoformat() if self.added_at else None,
        }


@dataclass
class AddTrackResult:
    status: str  # ok | closed | paused | limit | duplicate
    remaining: Optional[int] = None
    limit: Optional[int] = None


class TracksService:
    def __init__(self, db: Db):
        self.db = db
        self._on_changed: Optional[Callable[[], None]] = None

    def set_notifier(self, callback: Optional[Callable[[], None]]) -> None:
        self._on_changed = callback

    def _notify_changed(self) -> None:
        cb = self._on_changed
        if cb is None:
            return
        try:
            cb()
        except Exception:  # pragma: no cover - defensive
            logger.exception("Track change notifier failed")

    def _row_to_record(self, row: SpotifyTrack) -> TrackRecord:
        return TrackRecord(
            id=int(row.id),
            spotify_id=row.spotify_id,
            name=row.name,
            artist=row.artist,
            url=row.url,
            added_by=int(row.added_by),
            added_at=row.added_at,
        )

    def list_all_for_player(self) -> list[dict[str, Any]]:
        with self.db.session() as s:
            stmt = select(SpotifyTrack).order_by(
                SpotifyTrack.added_at.asc(), SpotifyTrack.id.asc()
            )
            return [self._row_to_record(t).to_dict() for t in s.scalars(stmt)]

    def list_all(self, limit: int = 10000) -> list[TrackRecord]:
        with self.db.session() as s:
            stmt = (
                select(SpotifyTrack)
                .order_by(SpotifyTrack.added_at.desc(), SpotifyTrack.id.desc())
                .limit(int(limit))
            )
            return [self._row_to_record(t) for t in s.scalars(stmt)]

    def list_tracks(self, limit: int = 100, offset: int = 0) -> list[SpotifyTrack]:
        with self.db.session() as s:
            stmt = (
                select(SpotifyTrack)
                .order_by(SpotifyTrack.added_at.desc())
                .limit(int(limit))
                .offset(int(offset))
            )
            return list(s.scalars(stmt))

    def get_track(self, track_id: int) -> Optional[SpotifyTrack]:
        with self.db.session() as s:
            return s.get(SpotifyTrack, int(track_id))

    def count_by_user(self, user_id: int) -> int:
        with self.db.session() as s:
            stmt = (
                select(func.count())
                .select_from(SpotifyTrack)
                .where(SpotifyTrack.added_by == int(user_id))
            )
            return int(s.scalar(stmt) or 0)

    def exists_spotify_id(self, spotify_id: str) -> bool:
        with self.db.session() as s:
            stmt = (
                select(SpotifyTrack.id)
                .where(SpotifyTrack.spotify_id == spotify_id)
                .limit(1)
            )
            return s.scalar(stmt) is not None

    def list_by_records(
        self, user_id: int, limit: int = 20, offset: int = 0
    ) -> list[TrackRecord]:
        with self.db.session() as s:
            stmt = (
                select(SpotifyTrack)
                .where(SpotifyTrack.added_by == int(user_id))
                .order_by(SpotifyTrack.added_at.desc(), SpotifyTrack.id.desc())
                .limit(int(limit))
                .offset(max(0, int(offset)))
            )
            return [self._row_to_record(t) for t in s.scalars(stmt)]

    def get_user_track(
        self, user_id: int, spotify_id: str
    ) -> Optional[TrackRecord]:
        with self.db.session() as s:
            stmt = (
                select(SpotifyTrack)
                .where(
                    SpotifyTrack.added_by == int(user_id),
                    SpotifyTrack.spotify_id == spotify_id,
                )
                .limit(1)
            )
            row = s.scalar(stmt)
            return self._row_to_record(row) if row is not None else None

    def add_track_for_user(
        self,
        *,
        user_id: int,
        spotify_id: str,
        name: str,
        artist: str,
        url: Optional[str],
    ) -> AddTrackResult:
        def _impl(s: Session) -> AddTrackResult:
            now_ts = int(time.time())
            close_ts = parse_int(
                setting_value(s, SettingKey.TRACKS_CLOSE_AT_TS, ""), None
            )
            if close_ts is not None and close_ts > 0 and now_ts >= close_ts:
                return AddTrackResult(status="closed", limit=None)
            accepting_raw = setting_value(
                s, SettingKey.TRACKS_ACCEPTING_ENABLED, "1"
            )
            accepting = (
                str(accepting_raw).strip().lower()
                not in {"0", "false", "no", "off"}
                if accepting_raw is not None and str(accepting_raw).strip()
                else True
            )
            if not accepting:
                return AddTrackResult(status="paused", limit=None)

            max_tracks = parse_int(
                setting_value(s, SettingKey.MAX_TRACKS_PER_USER, "3"), 3
            )
            if max_tracks is None or max_tracks < 0:
                max_tracks = 3
            count = int(
                s.scalar(
                    select(func.count())
                    .select_from(SpotifyTrack)
                    .where(SpotifyTrack.added_by == int(user_id))
                )
                or 0
            )
            if max_tracks != 0 and count >= max_tracks:
                return AddTrackResult(
                    status="limit", remaining=0, limit=max_tracks
                )

            row_id = insert_and_return_scalar(
                s,
                SpotifyTrack,
                {
                    "spotify_id": spotify_id,
                    "name": name,
                    "artist": artist,
                    "url": url,
                    "added_by": int(user_id),
                },
                column=SpotifyTrack.id,
                index_elements=["spotify_id"],
            )
            if row_id is None:
                return AddTrackResult(status="duplicate", limit=max_tracks)
            remaining = (max_tracks - (count + 1)) if max_tracks != 0 else None
            return AddTrackResult(
                status="ok", remaining=remaining, limit=max_tracks
            )

        result = self.db.run_tx(_impl, keys=(LockKey.TRACKS,), retries=4)
        if result.status == "ok":
            logger.info(
                "Track added spotify_id=%s by user_id=%s", spotify_id, user_id
            )
            self._notify_changed()
        return result

    def add_track(
        self,
        spotify_id: str,
        name: str,
        artist: str,
        url: Optional[str],
        added_by: int,
    ) -> bool:
        """Direct add used by the HTTP API (no per-user limit/closure checks)."""
        try:
            def _impl(s: Session) -> bool:
                row_id = insert_and_return_scalar(
                    s,
                    SpotifyTrack,
                    {
                        "spotify_id": spotify_id,
                        "name": name,
                        "artist": artist,
                        "url": url,
                        "added_by": int(added_by),
                    },
                    column=SpotifyTrack.id,
                    index_elements=["spotify_id"],
                )
                return row_id is not None

            ok = self.db.run_tx(_impl, keys=(LockKey.TRACKS,), retries=4)
        except IntegrityError:
            return False
        if ok:
            logger.info(
                "Track added spotify_id=%s by user_id=%s", spotify_id, added_by
            )
            self._notify_changed()
        return ok

    def create_track(
        self,
        *,
        spotify_id: str,
        name: str,
        artist: str,
        url: Optional[str],
        added_by: int,
    ) -> SpotifyTrack:
        def _impl(s: Session) -> SpotifyTrack:
            row_id = insert_and_return_scalar(
                s,
                SpotifyTrack,
                {
                    "spotify_id": spotify_id,
                    "name": name,
                    "artist": artist,
                    "url": url,
                    "added_by": int(added_by),
                },
                column=SpotifyTrack.id,
                index_elements=["spotify_id"],
            )
            if row_id is None:
                raise ServiceError(409, "Track already exists")
            row = s.get(SpotifyTrack, row_id)
            if row is None:
                raise ServiceError(500, "Failed to create track")
            return row

        obj = self.db.run_tx(_impl, keys=(LockKey.TRACKS,), retries=4)
        self._notify_changed()
        return obj

    def update_track(
        self,
        track_id: int,
        *,
        spotify_id: Any = ...,
        name: Any = ...,
        artist: Any = ...,
        url: Any = ...,
        added_by: Any = ...,
    ) -> SpotifyTrack:
        try:
            def _impl(s: Session) -> SpotifyTrack:
                obj = s.get(SpotifyTrack, int(track_id))
                if obj is None:
                    raise ServiceError(404, "Track not found")
                if spotify_id is not ... and spotify_id is not None:
                    obj.spotify_id = spotify_id
                if name is not ... and name is not None:
                    obj.name = name
                if artist is not ... and artist is not None:
                    obj.artist = artist
                if url is not ... and url is not None:
                    obj.url = url
                if added_by is not ... and added_by is not None:
                    obj.added_by = int(added_by)
                s.flush()
                return obj

            obj = self.db.run_tx(_impl, keys=(LockKey.TRACKS,), retries=4)
        except IntegrityError:
            raise ServiceError(409, "Track already exists")
        self._notify_changed()
        return obj

    def delete_track(self, track_id: int) -> None:
        def _impl(s: Session) -> None:
            obj = s.get(SpotifyTrack, int(track_id))
            if obj is None:
                raise ServiceError(404, "Track not found")
            s.delete(obj)

        self.db.run_tx(_impl, keys=(LockKey.TRACKS,), retries=4)
        self._notify_changed()

    def delete_track_for_user(self, user_id: int, spotify_id: str) -> int:
        def _impl(s: Session) -> int:
            res = s.execute(
                delete(SpotifyTrack).where(
                    SpotifyTrack.added_by == int(user_id),
                    SpotifyTrack.spotify_id == spotify_id,
                )
            )
            return int(getattr(res, "rowcount", 0) or 0)

        deleted = self.db.run_tx(_impl, keys=(LockKey.TRACKS,), retries=4)
        if deleted:
            logger.info(
                "Track deleted spotify_id=%s by user_id=%s",
                spotify_id,
                user_id,
            )
            self._notify_changed()
        return deleted

    def delete_by_user(self, user_id: int, spotify_id: str) -> int:
        return self.delete_track_for_user(user_id, spotify_id)

    def delete_track_by_id(
        self, track_id: int, expected_spotify_id: Optional[str] = None
    ) -> int:
        def _impl(s: Session) -> int:
            stmt = delete(SpotifyTrack).where(
                SpotifyTrack.id == int(track_id)
            )
            if expected_spotify_id is not None:
                stmt = stmt.where(SpotifyTrack.spotify_id == expected_spotify_id)
            res = s.execute(stmt)
            return int(getattr(res, "rowcount", 0) or 0)

        deleted = self.db.run_tx(_impl, keys=(LockKey.TRACKS,), retries=4)
        if deleted:
            logger.info("Deleted track id=%s", track_id)
            self._notify_changed()
        return deleted


