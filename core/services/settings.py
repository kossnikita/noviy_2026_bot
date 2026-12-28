from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from core.constants import (
    DEFAULT_MAX_TRACK_DURATION_MS,
    LockKey,
    OutboxJobKind,
    OutboxJobStatus,
    SettingKey,
)
from core.db import Db
from core.env import get_env
from core.errors import ServiceError
from core.models import Chat, DeliveryJob, Setting
from core.services.common import parse_int, setting_value, upsert_setting, utcnow
from core.services.guest_payments.fee import (
    FeeConfig,
    FeeConfigError,
    format_decimal_plain,
    parse_fee_config,
)
from core.sqlutil import insert_on_conflict_do_nothing

logger = logging.getLogger("core.services.settings")


class _UnsetType:
    def __repr__(self) -> str:
        return "UNSET"


UNSET = _UnsetType()


@dataclass(frozen=True)
class TrackSettings:
    max_tracks_per_user: int
    max_track_duration_ms: int
    tracks_close_at_ts: Optional[int]
    tracks_closed: bool
    tracks_accepting_enabled: bool = True

    @property
    def tracks_accepting(self) -> bool:
        return bool(self.tracks_accepting_enabled and not self.tracks_closed)


@dataclass(frozen=True)
class TrackSettingsPatch:
    max_tracks_per_user: Any = UNSET
    max_track_duration_ms: Any = UNSET
    tracks_close_at_ts: Any = UNSET


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


class SettingsService:
    def __init__(self, db: Db):
        self.db = db

    def get(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self.db.session() as s:
            return setting_value(s, key, default)

    def set(self, key: str, value: str) -> None:
        def _impl(s: Session) -> None:
            upsert_setting(s, key, value)

        self.db.run_tx(_impl, keys=(f"setting:{key}",), retries=3)
        logger.info("Setting %s=%s", key, value)

    def list_settings(self, limit: int = 200, offset: int = 0) -> list[Setting]:
        with self.db.session() as s:
            stmt = (
                select(Setting)
                .order_by(Setting.key)
                .limit(int(limit))
                .offset(int(offset))
            )
            return list(s.scalars(stmt))

    def get_setting(self, key: str) -> Optional[Setting]:
        with self.db.session() as s:
            return s.get(Setting, key)

    def upsert_setting(self, key: str, value: Optional[str]) -> Setting:
        def _impl(s: Session) -> Setting:
            return upsert_setting(s, key, value)

        return self.db.run_tx(_impl, keys=(f"setting:{key}",), retries=3)

    def delete_setting(self, key: str) -> None:
        def _impl(s: Session) -> None:
            obj = s.get(Setting, key)
            if obj is None:
                raise ServiceError(404, "Setting not found")
            s.delete(obj)

        self.db.run_tx(_impl, keys=(f"setting:{key}",), retries=3)

    def is_new_users_allowed(self) -> bool:
        raw = self.get(SettingKey.ALLOW_NEW_USERS, "1")
        return self._parse_bool(raw, default=True)

    def set_new_users_allowed(self, enabled: bool) -> bool:
        value = "1" if bool(enabled) else "0"

        def _impl(s: Session) -> None:
            upsert_setting(s, SettingKey.ALLOW_NEW_USERS, value)

        self.db.run_tx(
            _impl, keys=("setting:allow_new_users",), retries=4
        )
        logger.info("Set allow_new_users to %s", value)
        return bool(enabled)

    def toggle_new_users(self) -> str:
        def _impl(s: Session) -> str:
            cur = setting_value(s, SettingKey.ALLOW_NEW_USERS, "1") or "1"
            new = "0" if cur == "1" else "1"
            upsert_setting(s, SettingKey.ALLOW_NEW_USERS, new)
            return new

        new = self.db.run_tx(
            _impl, keys=("setting:allow_new_users",), retries=4
        )
        logger.info("Toggled allow_new_users to %s", new)
        return new

    @staticmethod
    def _parse_bool(raw: Optional[str], *, default: bool = True) -> bool:
        if raw is None or not str(raw).strip():
            return default
        return str(raw).strip().lower() not in {"0", "false", "no", "off"}

    def is_guest_features_enabled(self) -> bool:
        raw = self.get(SettingKey.GUEST_FEATURES_ENABLED, "1")
        return self._parse_bool(raw, default=True)

    def set_guest_features_enabled(self, enabled: bool) -> bool:
        value = "1" if bool(enabled) else "0"

        def _impl(s: Session) -> None:
            upsert_setting(s, SettingKey.GUEST_FEATURES_ENABLED, value)

        self.db.run_tx(
            _impl, keys=("setting:guest_features_enabled",), retries=4
        )
        logger.info("Set guest_features_enabled to %s", value)
        return bool(enabled)

    def toggle_guest_features(self) -> str:
        def _impl(s: Session) -> str:
            cur = setting_value(
                s, SettingKey.GUEST_FEATURES_ENABLED, "1"
            ) or "1"
            new = "0" if str(cur).strip() == "1" else "1"
            upsert_setting(s, SettingKey.GUEST_FEATURES_ENABLED, new)
            return new

        new = self.db.run_tx(
            _impl, keys=("setting:guest_features_enabled",), retries=4
        )
        logger.info("Toggled guest_features_enabled to %s", new)
        return new

    def get_tracks_accepting_enabled(self) -> bool:
        raw = self.get(SettingKey.TRACKS_ACCEPTING_ENABLED, "1")
        return self._parse_bool(raw, default=True)

    def _raw_guest_fee_values(self) -> tuple[str, str, str]:
        amount = self.get(SettingKey.GUEST_FEE_AMOUNT)
        if amount is None or not str(amount).strip():
            amount = get_env("GUEST_FEE_AMOUNT") or ""
        currency = get_env("GUEST_FEE_CURRENCY") or "KZT"
        tolerance = self.get(SettingKey.GUEST_FEE_TOLERANCE_PERCENT)
        if tolerance is None or not str(tolerance).strip():
            tolerance = get_env("GUEST_FEE_TOLERANCE_PERCENT") or "10"
        return (
            str(amount).strip(),
            str(currency).strip() or "KZT",
            str(tolerance).strip() or "10",
        )

    def get_guest_fee_settings(self) -> tuple[str, str, str]:
        amount, currency, tolerance = self._raw_guest_fee_values()
        try:
            fee = parse_fee_config(amount, currency, tolerance)
        except FeeConfigError:
            return amount, currency, tolerance
        return (
            format_decimal_plain(fee.amount),
            fee.currency_code,
            format_decimal_plain(fee.tolerance_percent),
        )

    def get_guest_fee_config(self) -> Optional[FeeConfig]:
        amount, currency, tolerance = self._raw_guest_fee_values()
        try:
            return parse_fee_config(amount, currency, tolerance)
        except FeeConfigError:
            return None

    def set_guest_fee_settings(
        self, amount_raw: str, tolerance_raw: str
    ) -> FeeConfig:
        _, currency, _ = self._raw_guest_fee_values()
        fee = parse_fee_config(amount_raw, currency, tolerance_raw)
        amount_value = format_decimal_plain(fee.amount)
        tolerance_value = format_decimal_plain(fee.tolerance_percent)

        def _impl(s: Session) -> None:
            upsert_setting(s, SettingKey.GUEST_FEE_AMOUNT, amount_value)
            upsert_setting(
                s,
                SettingKey.GUEST_FEE_TOLERANCE_PERCENT,
                tolerance_value,
            )

        self.db.run_tx(_impl, keys=("setting:guest_fee",), retries=4)
        logger.info(
            "Guest fee settings updated amount=%s tolerance=%s",
            amount_value,
            tolerance_value,
        )
        return fee

    def is_tracks_paused(self) -> bool:
        return not self.get_tracks_accepting_enabled()

    def set_tracks_accepting_enabled(self, enabled: bool) -> bool:
        value = "1" if bool(enabled) else "0"

        def _impl(s: Session) -> None:
            upsert_setting(s, SettingKey.TRACKS_ACCEPTING_ENABLED, value)

        self.db.run_tx(
            _impl,
            keys=(LockKey.TRACKS, "setting:tracks_accepting"),
            retries=4,
        )
        logger.info("Tracks accepting enabled set to %s", value)
        return bool(enabled)

    def get_max_tracks_per_user(self, fallback: int = 3) -> int:
        raw = (
            self.get(SettingKey.MAX_TRACKS_PER_USER, str(fallback))
            or str(fallback)
        ).strip()
        try:
            v = int(raw)
            if v >= 0:
                return v
        except Exception:
            pass
        return int(fallback)

    def set_max_tracks_per_user(self, value: int) -> int:
        n = int(value)
        if n < 0:
            raise ServiceError(422, "value must be >= 0")

        def _impl(s: Session) -> None:
            upsert_setting(s, SettingKey.MAX_TRACKS_PER_USER, str(n))

        self.db.run_tx(_impl, keys=(LockKey.TRACKS,), retries=4)
        logger.info("Tracks limit set to %s", n)
        return n

    def get_max_track_duration_ms(
        self, fallback: int = DEFAULT_MAX_TRACK_DURATION_MS
    ) -> int:
        raw = (
            self.get(
                SettingKey.MAX_TRACK_DURATION_MS, str(fallback)
            )
            or str(fallback)
        ).strip()
        try:
            value = int(raw)
            if value > 0:
                return value
        except Exception:
            pass
        return int(fallback)

    def set_max_track_duration_ms(self, value: int) -> int:
        ms = int(value)
        if ms <= 0:
            raise ServiceError(422, "value must be > 0")

        def _impl(s: Session) -> None:
            upsert_setting(s, SettingKey.MAX_TRACK_DURATION_MS, str(ms))

        self.db.run_tx(_impl, keys=(LockKey.TRACKS,), retries=4)
        logger.info("Max track duration set to %s ms", ms)
        return ms

    def get_tracks_close_ts(self) -> Optional[int]:
        value = self.get(SettingKey.TRACKS_CLOSE_AT_TS, "")
        parsed = parse_int(value, None)
        if parsed is None or parsed <= 0:
            return None
        return parsed

    def get_tracks_close_state(self) -> tuple[Optional[int], int]:
        def _impl(s: Session) -> tuple[Optional[int], int]:
            close_ts = parse_int(
                setting_value(s, SettingKey.TRACKS_CLOSE_AT_TS, ""), None
            )
            if close_ts is None or close_ts <= 0:
                close_ts = None
            announced = parse_int(
                setting_value(s, SettingKey.TRACKS_CLOSE_ANNOUNCED_FOR_TS, "0"), 0
            ) or 0
            return close_ts, announced

        return self.db.run_tx(_impl, retries=3)

    def is_tracks_closed(self, now_ts: Optional[int] = None) -> tuple[bool, Optional[int]]:
        close_ts = self.get_tracks_close_ts()
        if close_ts is None:
            return (False, None)
        now_value = int(now_ts if now_ts is not None else time.time())
        return (now_value >= close_ts, close_ts)

    def get_track_settings(
        self,
        *,
        fallback_max_tracks: int = 0,
        now_ts: Optional[int] = None,
    ) -> TrackSettings:
        fallback_tracks = int(fallback_max_tracks)
        if fallback_tracks < 0:
            fallback_tracks = 0
        fallback_duration = int(DEFAULT_MAX_TRACK_DURATION_MS)
        with self.db.session() as s:
            raw_tracks = setting_value(
                s, SettingKey.MAX_TRACKS_PER_USER, str(fallback_tracks)
            )
            max_tracks = parse_int(raw_tracks, fallback_tracks)
            if max_tracks is None or max_tracks < 0:
                max_tracks = fallback_tracks

            raw_duration = setting_value(
                s, SettingKey.MAX_TRACK_DURATION_MS, str(fallback_duration)
            )
            max_duration = parse_int(raw_duration, fallback_duration)
            if max_duration is None or max_duration <= 0:
                max_duration = fallback_duration

            close_ts = parse_int(
                setting_value(s, SettingKey.TRACKS_CLOSE_AT_TS, ""), None
            )
            if close_ts is None or close_ts <= 0:
                close_ts = None

            raw_accepting = setting_value(
                s, SettingKey.TRACKS_ACCEPTING_ENABLED, "1"
            )
            accepting_enabled = self._parse_bool(raw_accepting, default=True)

        now_value = int(now_ts if now_ts is not None else time.time())
        closed = close_ts is not None and now_value >= close_ts
        return TrackSettings(
            max_tracks_per_user=int(max_tracks),
            max_track_duration_ms=int(max_duration),
            tracks_close_at_ts=close_ts,
            tracks_closed=bool(closed),
            tracks_accepting_enabled=bool(accepting_enabled),
        )

    @staticmethod
    def _write_tracks_close_in_tx(s: Session, close_ts: Optional[int]) -> None:
        upsert_setting(
            s,
            SettingKey.TRACKS_CLOSE_AT_TS,
            str(close_ts) if close_ts is not None else "0",
        )
        upsert_setting(s, SettingKey.TRACKS_CLOSE_ANNOUNCED_FOR_TS, "0")
        s.execute(
            update(DeliveryJob)
            .where(
                DeliveryJob.kind == OutboxJobKind.TRACKS_CLOSE_ANNOUNCE,
                DeliveryJob.status.in_(
                    [
                        OutboxJobStatus.PENDING,
                        OutboxJobStatus.PROCESSING,
                    ]
                ),
            )
            .values(
                status=OutboxJobStatus.CANCELLED.value,
                lease_until=None,
                updated_at=utcnow(),
            )
        )

    def apply_track_settings(
        self,
        patch: TrackSettingsPatch,
        *,
        fallback_max_tracks: int = 0,
        now_ts: Optional[int] = None,
    ) -> TrackSettings:
        max_tracks: Optional[int] = None
        if patch.max_tracks_per_user is not UNSET:
            max_tracks = int(patch.max_tracks_per_user)
            if max_tracks < 0:
                raise ServiceError(422, "value must be >= 0")
        duration_ms: Optional[int] = None
        if patch.max_track_duration_ms is not UNSET:
            duration_ms = int(patch.max_track_duration_ms)
            if duration_ms <= 0:
                raise ServiceError(422, "value must be > 0")
        close_value: Any = UNSET
        normalized_close: Optional[int] = None
        if patch.tracks_close_at_ts is not UNSET:
            if patch.tracks_close_at_ts is None:
                close_value = None
            else:
                parsed_close = int(patch.tracks_close_at_ts)
                if parsed_close <= 0:
                    raise ServiceError(422, "value must be > 0")
                normalized_close = parsed_close
                close_value = parsed_close

        def _impl(s: Session) -> None:
            if max_tracks is not None:
                upsert_setting(
                    s, SettingKey.MAX_TRACKS_PER_USER, str(max_tracks)
                )
            if duration_ms is not None:
                upsert_setting(
                    s, SettingKey.MAX_TRACK_DURATION_MS, str(duration_ms)
                )
            if close_value is not UNSET:
                self._write_tracks_close_in_tx(s, normalized_close)

        if (
            max_tracks is not None
            or duration_ms is not None
            or close_value is not UNSET
        ):
            self.db.run_tx(
                _impl,
                keys=(LockKey.TRACKS, "setting:tracks_close"),
                retries=4,
            )
        logger.info(
            "Track settings updated max_tracks=%s duration_ms=%s close_ts=%s",
            max_tracks,
            duration_ms,
            normalized_close if close_value is not UNSET else UNSET,
        )
        return self.get_track_settings(
            fallback_max_tracks=fallback_max_tracks, now_ts=now_ts
        )

    def set_tracks_close(self, close_ts: Optional[int]) -> int:
        """Atomically set/disable tracks close time and cancel stale announcements."""
        normalized = int(close_ts) if close_ts is not None else None
        if normalized is not None and normalized <= 0:
            normalized = None

        def _impl(s: Session) -> int:
            self._write_tracks_close_in_tx(s, normalized)
            return 0 if normalized is None else normalized

        result = self.db.run_tx(
            _impl, keys=("setting:tracks_close",), retries=4
        )
        logger.info("Tracks close time set to %s", result)
        return result

    def maybe_schedule_tracks_close_announcement(
        self, now_ts: Optional[int] = None
    ) -> int:
        now_value = int(now_ts if now_ts is not None else time.time())

        def _impl(s: Session) -> int:
            close_ts = parse_int(
                setting_value(s, SettingKey.TRACKS_CLOSE_AT_TS, ""), None
            )
            if close_ts is None or close_ts <= 0:
                return 0
            if not (close_ts - 15 * 60 <= now_value < close_ts):
                return 0
            announced = parse_int(
                setting_value(s, SettingKey.TRACKS_CLOSE_ANNOUNCED_FOR_TS, "0"), 0
            ) or 0
            if announced == close_ts:
                return 0
            chat_ids = [
                int(cid)
                for cid in s.scalars(
                    select(Chat.chat_id).where(
                        Chat.type.in_(["group", "supergroup"])
                    )
                )
            ]
            created = 0
            for chat_id in chat_ids:
                dedup = f"tracks_close:{close_ts}:{chat_id}"
                existing_job = s.scalar(
                    select(DeliveryJob).where(DeliveryJob.dedup_key == dedup)
                )
                if existing_job is not None:
                    if existing_job.status == OutboxJobStatus.CANCELLED:
                        existing_job.status = OutboxJobStatus.PENDING.value
                        existing_job.available_at = utcnow()
                        existing_job.updated_at = utcnow()
                        existing_job.attempts = 0
                        existing_job.last_error = None
                        existing_job.lease_until = None
                        created += 1
                    continue
                row_id = insert_on_conflict_do_nothing(
                    s,
                    DeliveryJob,
                    {
                        "kind": OutboxJobKind.TRACKS_CLOSE_ANNOUNCE,
                        "dedup_key": dedup,
                        "payload_json": json.dumps(
                            {"close_ts": close_ts, "chat_id": chat_id},
                            ensure_ascii=False,
                        ),
                        "status": OutboxJobStatus.PENDING.value,
                        "available_at": utcnow(),
                    },
                    index_elements=["dedup_key"],
                    returning=DeliveryJob.id,
                ).scalar_one_or_none()
                if row_id is not None:
                    created += 1
            upsert_setting(
                s, SettingKey.TRACKS_CLOSE_ANNOUNCED_FOR_TS, str(close_ts)
            )
            return created

        created = self.db.run_tx(
            _impl, keys=("setting:tracks_close",), retries=4
        )
        if created:
            logger.info(
                "Scheduled tracks close announcement jobs: %s", created
            )
        return created


