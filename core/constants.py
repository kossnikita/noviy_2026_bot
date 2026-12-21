from __future__ import annotations

from enum import StrEnum


class SettingKey(StrEnum):
    ALLOW_NEW_USERS = "allow_new_users"
    GUEST_FEATURES_ENABLED = "guest_features_enabled"
    MAX_TRACKS_PER_USER = "max_tracks_per_user"
    TRACKS_CLOSE_AT_TS = "tracks_close_at_ts"
    TRACKS_CLOSE_ANNOUNCED_FOR_TS = "tracks_close_announced_for_ts"


class OutboxJobKind(StrEnum):
    VOUCHER_DM = "voucher_dm"
    TRACKS_CLOSE_ANNOUNCE = "tracks_close_announce"
    TD_MEDIA_SHOWN = "td_media_shown"


class OutboxJobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    DONE = "done"
    DEAD = "dead"
    CANCELLED = "cancelled"


class LockKey(StrEnum):
    TRACKS = "tracks"
    TD_EVENTS = "td:events"


class TdControlAction(StrEnum):
    BLACKOUT = "blackout"
    PAUSE = "pause"
    NEXT = "next"
    PHASE = "phase"
    CHAT_MEDIA = "chat_media"


class TdPhase(StrEnum):
    AUTO = "auto"
    SBOR = "sbor"
    RAZGON = "razgon"
    MIDNIGHT = "midnight"
    PEAK = "peak"
    TRIP = "trip"
    DAWN = "dawn"
