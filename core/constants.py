from __future__ import annotations

from enum import StrEnum


class SettingKey(StrEnum):
    ALLOW_NEW_USERS = "allow_new_users"
    MAX_TRACKS_PER_USER = "max_tracks_per_user"
    TRACKS_CLOSE_AT_TS = "tracks_close_at_ts"
    TRACKS_CLOSE_ANNOUNCED_FOR_TS = "tracks_close_announced_for_ts"


class OutboxJobKind(StrEnum):
    VOUCHER_DM = "voucher_dm"
    TRACKS_CLOSE_ANNOUNCE = "tracks_close_announce"


class OutboxJobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    DONE = "done"
    DEAD = "dead"
    CANCELLED = "cancelled"


class LockKey(StrEnum):
    TRACKS = "tracks"
