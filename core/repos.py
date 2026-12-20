from __future__ import annotations

from typing import Iterable, Optional

from core.db import Db
from core.services import (
    BlacklistService,
    ChatService,
    SettingsService,
    TracksService,
    UserService,
)


class UserRepo:
    """Compatibility repository wrapper over UserService."""

    def __init__(self, db: Db):
        self.db = db
        self._svc = UserService(db)

    def upsert_user(
        self,
        user_id: int,
        username: Optional[str],
        first: Optional[str],
        last: Optional[str],
        is_admin: bool,
        is_blacklisted: bool = False,
    ) -> None:
        self._svc.upsert_user(
            user_id, username, first, last, is_admin, is_blacklisted
        )

    def exists(self, user_id: int) -> bool:
        return self._svc.exists(user_id)

    def set_blacklisted(self, user_id: int, value: bool) -> None:
        self._svc.set_blacklisted(user_id, value)

    def blacklist_by_username(self, username: str) -> int:
        return self._svc.blacklist_by_username(username)

    def touch_activity(self, user_id: int) -> None:
        self._svc.touch_activity(user_id)

    def get_activity(self, user_id: int) -> Optional[tuple]:
        return self._svc.get_activity(user_id)

    def count(self) -> int:
        return self._svc.count()

    def all_ids(self) -> Iterable[int]:
        return self._svc.all_ids()


class ChatRepo:
    def __init__(self, db: Db):
        self.db = db
        self._svc = ChatService(db)

    def upsert_chat(
        self, chat_id: int, chat_type: str, title: Optional[str]
    ) -> None:
        self._svc.upsert_chat(chat_id, chat_type, title)

    def count(self) -> int:
        return self._svc.count()

    def group_chat_ids(self) -> Iterable[int]:
        return self._svc.group_chat_ids()


class BlacklistRepo:
    def __init__(self, db: Db):
        self.db = db
        self._svc = BlacklistService(db)

    def add(self, tag: str, note: Optional[str] = None) -> None:
        self._svc.add(tag, note)

    def remove(self, tag: str) -> None:
        self._svc.remove(tag)

    def list(self) -> Iterable[tuple]:
        return self._svc.list()

    def matches(self, username: Optional[str]) -> bool:
        return self._svc.matches(username)


class SettingsRepo:
    def __init__(self, db: Db):
        self.db = db
        self._svc = SettingsService(db)

    def get(self, key: str, default: Optional[str] = None) -> Optional[str]:
        return self._svc.get(key, default)

    def set(self, key: str, value: str) -> None:
        self._svc.set(key, value)


class SpotifyTracksRepo:
    def __init__(self, db: Db):
        self.db = db
        self._svc = TracksService(db)

    def count_by_user(self, user_id: int) -> int:
        return self._svc.count_by_user(user_id)

    def exists_spotify_id(self, spotify_id: str) -> bool:
        return self._svc.exists_spotify_id(spotify_id)

    def add_track(
        self,
        spotify_id: str,
        name: str,
        artist: str,
        url: Optional[str],
        added_by: int,
    ) -> bool:
        return self._svc.add_track(
            spotify_id=spotify_id,
            name=name,
            artist=artist,
            url=url,
            added_by=added_by,
        )

    def list_all(self, limit: int = 10000):
        return [r.to_dict() for r in self._svc.list_all(limit=limit)]

    def list_by_user(self, user_id: int, limit: int = 20):
        return self._svc.list_by_user(user_id, limit=limit)

    def delete_by_user(self, user_id: int, spotify_id: str) -> int:
        return self._svc.delete_track_for_user(user_id, spotify_id)
