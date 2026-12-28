from __future__ import annotations

from enum import StrEnum

DEFAULT_MAX_TRACK_DURATION_MS = 4 * 60 * 1000 + 30 * 1000  # 4:30


class SettingKey(StrEnum):
    ALLOW_NEW_USERS = "allow_new_users"
    GUEST_FEATURES_ENABLED = "guest_features_enabled"
    MAX_TRACKS_PER_USER = "max_tracks_per_user"
    MAX_TRACK_DURATION_MS = "max_track_duration_ms"
    TRACKS_CLOSE_AT_TS = "tracks_close_at_ts"
    TRACKS_CLOSE_ANNOUNCED_FOR_TS = "tracks_close_announced_for_ts"
    TRACKS_ACCEPTING_ENABLED = "tracks_accepting_enabled"
    GUEST_FEE_AMOUNT = "guest_fee_amount"
    GUEST_FEE_TOLERANCE_PERCENT = "guest_fee_tolerance_percent"
    GUEST_PAYMENT_REMINDER_LAST_DATE = "guest_payment_reminder_last_date"


class OutboxJobKind(StrEnum):
    VOUCHER_DM = "voucher_dm"
    TRACKS_CLOSE_ANNOUNCE = "tracks_close_announce"
    TD_MEDIA_SHOWN = "td_media_shown"
    GUEST_PAYMENT_REMINDER = "guest_payment_reminder"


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
