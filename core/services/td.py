from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Mapping, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.constants import (
    LockKey,
    OutboxJobKind,
    TdControlAction,
    TdPhase,
)
from core.db import Db
from core.models import Blacklist, Photo, TdEvent, TdScreenState, User
from core.services.common import normalize_username, utcnow
from core.services.outbox import enqueue_delivery_job_in_tx

logger = logging.getLogger("core.services.td")

COMMAND_REPLAY_TTL = timedelta(seconds=30)
STATUS_STALE_AFTER = timedelta(seconds=30)

_FACE_CAPTION_RE = re.compile(
    r"^\s*/(?:я|me)(?:\s+(.*))?\s*$", re.IGNORECASE
)

_VALID_PHASES = {p.value for p in TdPhase}
_VALID_ACTIONS = {a.value for a in TdControlAction}


def to_utc_iso(value: Optional[datetime] = None) -> str:
    if value is None:
        dt = datetime.now(UTC)
    elif value.tzinfo is None:
        dt = value.replace(tzinfo=UTC)
    else:
        dt = value.astimezone(UTC)
    return dt.isoformat()


def _to_naive_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def build_td_message(
    msg_type: str,
    data: dict[str, Any],
    *,
    seq: Optional[int] = None,
    ts: Optional[datetime] = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {"v": 1, "type": msg_type}
    if seq is not None:
        message["seq"] = int(seq)
    message["ts"] = to_utc_iso(ts)
    message["data"] = data
    return message


def parse_face_caption(
    caption: Optional[str],
) -> tuple[list[str], Optional[str]]:
    if not caption:
        return [], None
    match = _FACE_CAPTION_RE.match(caption)
    if not match:
        return [], None
    person_raw = (match.group(1) or "").strip()
    return ["face"], person_raw or None


def display_name(
    first_name: Optional[str],
    last_name: Optional[str],
    username: Optional[str],
    tg_id: Optional[int] = None,
) -> str:
    parts = [
        str(part).strip()
        for part in (first_name, last_name)
        if str(part or "").strip()
    ]
    if parts:
        return " ".join(parts)
    if username and str(username).strip():
        return str(username).strip().lstrip("@")
    if tg_id is not None:
        return f"ID {tg_id}"
    return "Гость"


def _display_user_name(user: Optional[User], tg_id: int) -> str:
    if user is None:
        return f"ID {tg_id}"
    return display_name(
        user.first_name, user.last_name, user.username, tg_id
    )


def _author_payload(
    tg_id: int,
    name: Optional[str],
    username: Optional[str],
) -> dict[str, Any]:
    return {
        "tg_id": int(tg_id),
        "name": (name or f"ID {tg_id}").strip() or f"ID {tg_id}",
        "username": username or None,
    }


def _by_payload(by: Mapping[str, Any]) -> dict[str, Any]:
    tg_id = int(by.get("tg_id") or 0)
    name = str(by.get("name") or "").strip()
    if not name:
        name = f"ID {tg_id}" if tg_id else "Админ"
    return {"tg_id": tg_id, "name": name}


def _photo_kind(photo: Photo) -> str:
    return "photo" if photo.media_type == "photo" else "video"


@dataclass
class BanResult:
    updated_users: int
    events: list[dict[str, Any]]


@dataclass
class TdStatusSnapshot:
    data: Optional[dict[str, Any]]
    received_at: Optional[datetime]

    def is_stale(
        self,
        now: Optional[datetime] = None,
        max_age_s: float = 30.0,
    ) -> bool:
        if self.data is None or self.received_at is None:
            return True
        current = now or utcnow()
        if current.tzinfo is not None:
            current = current.astimezone(UTC).replace(tzinfo=None)
        age = (current - self.received_at).total_seconds()
        return age > max_age_s


class TdEventBus:
    """In-process wakeup signal for WebSocket clients.

    The database journal stays the source of truth; this only wakes live
    listeners immediately after a commit. WS loops also have a fallback poll.
    """

    def __init__(self) -> None:
        self._version = 0
        self._cond: Optional[asyncio.Condition] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def _ensure(self) -> asyncio.Condition:
        loop = asyncio.get_running_loop()
        if self._cond is None or self._loop is not loop:
            self._cond = asyncio.Condition()
            self._loop = loop
        return self._cond

    @property
    def version(self) -> int:
        return self._version

    def bind_loop(self) -> None:
        self._ensure()

    async def notify(self) -> None:
        cond = self._ensure()
        async with cond:
            self._version += 1
            cond.notify_all()

    def notify_threadsafe(self) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            self._version += 1
            return
        try:
            loop.call_soon_threadsafe(
                lambda: asyncio.create_task(self.notify())
            )
        except RuntimeError:
            self._version += 1

    async def wait_for_change(
        self,
        seen_version: int,
        timeout: Optional[float] = None,
    ) -> int:
        cond = self._ensure()
        async with cond:
            if self._version > seen_version:
                return self._version
            try:
                if timeout is None:
                    await cond.wait_for(
                        lambda: self._version > seen_version
                    )
                else:
                    await asyncio.wait_for(
                        cond.wait_for(
                            lambda: self._version > seen_version
                        ),
                        timeout=timeout,
                    )
            except (asyncio.TimeoutError, TimeoutError):
                pass
            return self._version


class TdService:
    def __init__(self, db: Db):
        self.db = db
        self._notifier = None
        self._media_url_resolver = None

    def set_notifier(self, notifier) -> None:
        self._notifier = notifier

    def set_media_url_resolver(self, resolver) -> None:
        self._media_url_resolver = resolver

    def _notify(self) -> None:
        callback = self._notifier
        if callback is None:
            return
        try:
            callback()
        except Exception:
            logger.exception("Failed to notify TD event bus")

    def notify_event(self) -> None:
        self._notify()

    # ------------------------------------------------------------------
    # events / state
    # ------------------------------------------------------------------

    def _ensure_state_in_tx(self, s: Session) -> TdScreenState:
        state = s.get(TdScreenState, 1)
        if state is None:
            state = TdScreenState(
                id=1,
                blackout=False,
                paused=False,
                phase=TdPhase.AUTO.value,
                chat_media=True,
                updated_at=utcnow(),
            )
            s.add(state)
            s.flush()
        return state

    def _insert_event(
        self,
        s: Session,
        event_type: str,
        data: dict[str, Any],
        *,
        created_at: Optional[datetime] = None,
    ) -> TdEvent:
        row = TdEvent(
            type=event_type,
            data_json=json.dumps(data, ensure_ascii=False),
            created_at=_to_naive_utc(created_at) or utcnow(),
        )
        s.add(row)
        s.flush()
        return row

    def _row_to_message(
        self, row: TdEvent, *, session: Optional[Session] = None
    ) -> dict[str, Any]:
        try:
            data = json.loads(row.data_json or "{}")
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        if row.type == "media.new" and self._media_url_resolver is not None:
            media_id = data.get("id")
            if media_id:
                try:
                    if session is not None:
                        photo = session.scalar(
                            select(Photo).where(
                                Photo.public_id == str(media_id)
                            )
                        )
                    else:
                        with self.db.session() as s:
                            photo = s.scalar(
                                select(Photo).where(
                                    Photo.public_id == str(media_id)
                                )
                            )
                    if photo is not None:
                        data["url"] = self._media_url_resolver(photo.name)
                except Exception:
                    logger.exception(
                        "Failed to refresh media URL id=%s", media_id
                    )
        return build_td_message(
            row.type, data, seq=int(row.seq), ts=row.created_at
        )

    def get_seq_head(self) -> int:
        with self.db.session() as s:
            value = s.scalar(select(func.max(TdEvent.seq)))
            return int(value or 0)

    def get_state(self) -> dict[str, Any]:
        def _impl(s: Session) -> dict[str, Any]:
            state = self._ensure_state_in_tx(s)
            return {
                "blackout": bool(state.blackout),
                "paused": bool(state.paused),
                "phase": str(state.phase or TdPhase.AUTO.value),
                "chat_media": bool(state.chat_media),
            }

        return self.db.run_tx(
            _impl, keys=(LockKey.TD_EVENTS.value,), retries=4
        )

    def list_events_after(self, seq: int) -> list[dict[str, Any]]:
        with self.db.session() as s:
            rows = list(
                s.scalars(
                    select(TdEvent)
                    .where(TdEvent.seq > int(seq))
                    .order_by(TdEvent.seq)
                )
            )
            return [self._row_to_message(row, session=s) for row in rows]

    def replay_events(
        self,
        since: int,
        *,
        now: Optional[datetime] = None,
    ) -> list[dict[str, Any]]:
        now_dt = _to_naive_utc(now) or utcnow()
        cutoff = now_dt - COMMAND_REPLAY_TTL
        with self.db.session() as s:
            rows = list(
                s.scalars(
                    select(TdEvent)
                    .where(TdEvent.seq > int(since))
                    .order_by(TdEvent.seq)
                )
            )
            result: list[dict[str, Any]] = []
            for row in rows:
                if row.type == "control":
                    continue
                if row.type == "command" and row.created_at < cutoff:
                    continue
                result.append(self._row_to_message(row, session=s))
            return result

    # ------------------------------------------------------------------
    # media events
    # ------------------------------------------------------------------

    def emit_media_new_in_tx(
        self,
        s: Session,
        *,
        photo: Photo,
        url: str,
        author_name: Optional[str],
        author_username: Optional[str],
        tags: Optional[list[str]] = None,
        person: Optional[str] = None,
        created_at: Optional[datetime] = None,
    ) -> Optional[TdEvent]:
        if not photo.public_id:
            return None
        author_tg_id = int(photo.added_by)
        if not author_name:
            user = s.get(User, author_tg_id)
            author_name = _display_user_name(user, author_tg_id)
            if not author_username and user is not None:
                author_username = user.username
        kind = _photo_kind(photo)
        data: dict[str, Any] = {
            "id": photo.public_id,
            "kind": kind,
            "url": url,
            "sha256": photo.sha256 or "",
            "size_bytes": int(photo.file_size or 0),
            "width": int(photo.width or 0),
            "height": int(photo.height or 0),
        }
        if kind == "video":
            data["duration_s"] = photo.duration
            data["fps"] = photo.fps
            data["source_duration_s"] = photo.source_duration
        data.update(
            {
                "author": _author_payload(
                    author_tg_id, author_name, author_username
                ),
                "caption": photo.caption,
                "tags": list(tags or []),
                "person": person,
                "tg": {
                    "chat_id": photo.chat_id,
                    "message_id": photo.message_id,
                },
                "created_at": to_utc_iso(
                    _to_naive_utc(created_at or photo.message_date)
                ),
            }
        )
        if not str(url).startswith("https://"):
            logger.warning(
                "media.new url is not absolute HTTPS: id=%s url=%r",
                photo.public_id,
                url,
            )
        return self._insert_event(s, "media.new", data)

    def _remove_photo_in_tx(
        self,
        s: Session,
        photo: Photo,
        reason: str,
        by: Mapping[str, Any],
        *,
        now: Optional[datetime] = None,
    ) -> Optional[TdEvent]:
        if photo.removed_at is not None or not photo.public_id:
            return None
        photo.removed_at = now or utcnow()
        photo.removed_reason = reason
        data = {
            "id": photo.public_id,
            "reason": reason,
            "by": _by_payload(by),
        }
        return self._insert_event(s, "media.removed", data)

    def remove_media_by_chat_message(
        self,
        chat_id: int,
        message_id: int,
        by: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        def _impl(s: Session) -> list[TdEvent]:
            photos = list(
                s.scalars(
                    select(Photo)
                    .where(
                        Photo.chat_id == int(chat_id),
                        Photo.message_id == int(message_id),
                        Photo.public_id.is_not(None),
                        Photo.removed_at.is_(None),
                    )
                    .order_by(Photo.id)
                )
            )
            events: list[TdEvent] = []
            for photo in photos:
                event = self._remove_photo_in_tx(
                    s, photo, "admin", by
                )
                if event is not None:
                    events.append(event)
            return events

        rows = self.db.run_tx(
            _impl, keys=(LockKey.TD_EVENTS.value,), retries=4
        )
        if rows:
            self._notify()
        return [self._row_to_message(row) for row in rows]

    def remove_media_by_id(
        self,
        photo_id: int,
        by: Mapping[str, Any],
    ) -> Optional[dict[str, Any]]:
        """Soft-delete a photo by DB id.

        Returns the ``media.removed`` event message, ``{}`` when the photo
        was removed but has no ``public_id`` (no event emitted), or ``None``
        when the photo is missing or already removed.
        """

        def _impl(s: Session) -> tuple[bool, Optional[TdEvent]]:
            photo = s.get(Photo, int(photo_id))
            if photo is None or photo.removed_at is not None:
                return False, None
            if not photo.public_id:
                photo.removed_at = utcnow()
                photo.removed_reason = "api"
                return True, None
            event = self._remove_photo_in_tx(s, photo, "api", by)
            return True, event

        removed, row = self.db.run_tx(
            _impl, keys=(LockKey.TD_EVENTS.value,), retries=4
        )
        if not removed:
            return None
        if row is not None:
            self._notify()
        return self._row_to_message(row) if row is not None else {}

    def is_author_banned(
        self, tg_id: int, username: Optional[str]
    ) -> bool:
        with self.db.session() as s:
            user = s.get(User, int(tg_id))
            if user is not None and user.is_blacklisted:
                return True
            norm = normalize_username(username)
            return bool(norm and s.get(Blacklist, norm) is not None)

    def ban_author(
        self, username: str, by: Mapping[str, Any]
    ) -> BanResult:
        norm = normalize_username(username)
        if not norm:
            return BanResult(updated_users=0, events=[])
        by_payload = _by_payload(by)

        def _impl(s: Session) -> tuple[int, list[TdEvent]]:
            tag = s.get(Blacklist, norm)
            if tag is None:
                s.add(Blacklist(tag=norm, note="td ban"))
                s.flush()
            users = list(
                s.scalars(
                    select(User).where(func.lower(User.username) == norm)
                )
            )
            user_ids: list[int] = []
            for user in users:
                user.is_blacklisted = True
                user_ids.append(int(user.id))
            events: list[TdEvent] = []
            if user_ids:
                photos = list(
                    s.scalars(
                        select(Photo)
                        .where(
                            Photo.added_by.in_(user_ids),
                            Photo.public_id.is_not(None),
                            Photo.removed_at.is_(None),
                        )
                        .order_by(Photo.id)
                    )
                )
                now = utcnow()
                for photo in photos:
                    event = self._remove_photo_in_tx(
                        s, photo, "ban", by_payload, now=now
                    )
                    if event is not None:
                        events.append(event)
            return len(users), events

        updated, rows = self.db.run_tx(
            _impl,
            keys=(f"username:{norm}", LockKey.TD_EVENTS.value),
            retries=4,
        )
        if rows:
            self._notify()
        return BanResult(
            updated_users=updated,
            events=[self._row_to_message(row) for row in rows],
        )

    def unban_author(self, username: str) -> int:
        norm = normalize_username(username)
        if not norm:
            return 0

        def _impl(s: Session) -> int:
            tag = s.get(Blacklist, norm)
            if tag is not None:
                s.delete(tag)
                s.flush()
            users = list(
                s.scalars(
                    select(User).where(func.lower(User.username) == norm)
                )
            )
            for user in users:
                user.is_blacklisted = False
            return len(users)

        return self.db.run_tx(
            _impl, keys=(f"username:{norm}",), retries=4
        )

    def get_media_by_chat_message(
        self, chat_id: int, message_id: int
    ) -> Optional[Photo]:
        with self.db.session() as s:
            return s.scalar(
                select(Photo)
                .where(
                    Photo.chat_id == int(chat_id),
                    Photo.message_id == int(message_id),
                    Photo.public_id.is_not(None),
                    Photo.removed_at.is_(None),
                )
                .order_by(Photo.id)
                .limit(1)
            )

    def get_media_by_public_id(self, public_id: str) -> Optional[Photo]:
        if not public_id:
            return None
        with self.db.session() as s:
            return s.scalar(
                select(Photo).where(
                    Photo.public_id == str(public_id),
                    Photo.removed_at.is_(None),
                )
            )

    def record_media_shown(self, public_id: str) -> bool:
        if not public_id:
            return False

        def _impl(s: Session) -> bool:
            photo = s.scalar(
                select(Photo).where(
                    Photo.public_id == str(public_id),
                    Photo.removed_at.is_(None),
                )
            )
            if photo is None:
                return False
            if photo.chat_id is None or photo.message_id is None:
                return False
            enqueue_delivery_job_in_tx(
                s,
                kind=OutboxJobKind.TD_MEDIA_SHOWN.value,
                dedup_key=f"td:shown:{public_id}",
                payload={
                    "media_id": public_id,
                    "chat_id": int(photo.chat_id),
                    "message_id": int(photo.message_id),
                },
            )
            return True

        return bool(
            self.db.run_tx(
                _impl, keys=(f"td:shown:{public_id}",), retries=4
            )
        )

    # ------------------------------------------------------------------
    # commands / controls
    # ------------------------------------------------------------------

    def emit_command(
        self,
        name: str,
        args: Optional[dict[str, Any]],
        author: Mapping[str, Any],
        *,
        created_at: Optional[datetime] = None,
    ) -> dict[str, Any]:
        event_id = f"c_{secrets.token_hex(6)}"
        author_payload = _author_payload(
            int(author.get("tg_id") or 0),
            author.get("name"),
            author.get("username"),
        )
        data = {
            "id": event_id,
            "name": str(name),
            "args": dict(args or {}),
            "author": author_payload,
        }

        def _impl(s: Session) -> TdEvent:
            return self._insert_event(
                s, "command", data, created_at=created_at
            )

        row = self.db.run_tx(
            _impl, keys=(LockKey.TD_EVENTS.value,), retries=4
        )
        self._notify()
        return self._row_to_message(row)

    def apply_control(
        self,
        action: str,
        value: Any,
        by: Mapping[str, Any],
    ) -> Optional[dict[str, Any]]:
        act = str(action or "").strip()
        if act not in _VALID_ACTIONS:
            return None
        if act in {
            TdControlAction.BLACKOUT.value,
            TdControlAction.PAUSE.value,
            TdControlAction.CHAT_MEDIA.value,
        }:
            if not isinstance(value, bool):
                return None
        elif act == TdControlAction.NEXT.value:
            if value is not None:
                return None
        elif act == TdControlAction.PHASE.value:
            if not isinstance(value, str) or value not in _VALID_PHASES:
                return None

        by_payload = _by_payload(by)

        def _impl(s: Session) -> TdEvent:
            state = self._ensure_state_in_tx(s)
            if act == TdControlAction.BLACKOUT.value:
                state.blackout = bool(value)
            elif act == TdControlAction.PAUSE.value:
                state.paused = bool(value)
            elif act == TdControlAction.PHASE.value:
                state.phase = str(value)
            elif act == TdControlAction.CHAT_MEDIA.value:
                state.chat_media = bool(value)
            state.updated_at = utcnow()
            event_value: Any = value
            if act == TdControlAction.NEXT.value:
                event_value = None
            return self._insert_event(
                s,
                "control",
                {"action": act, "value": event_value, "by": by_payload},
            )

        row = self.db.run_tx(
            _impl, keys=(LockKey.TD_EVENTS.value,), retries=4
        )
        if row is not None:
            self._notify()
        return self._row_to_message(row) if row is not None else None

    def toggle_blackout(self, by: Mapping[str, Any]) -> dict[str, Any]:
        by_payload = _by_payload(by)

        def _impl(s: Session) -> TdEvent:
            state = self._ensure_state_in_tx(s)
            new_value = not bool(state.blackout)
            state.blackout = new_value
            state.updated_at = utcnow()
            return self._insert_event(
                s,
                "control",
                {
                    "action": TdControlAction.BLACKOUT.value,
                    "value": new_value,
                    "by": by_payload,
                },
            )

        row = self.db.run_tx(
            _impl, keys=(LockKey.TD_EVENTS.value,), retries=4
        )
        self._notify()
        return self._row_to_message(row)

    # ------------------------------------------------------------------
    # TD upstream status
    # ------------------------------------------------------------------

    def update_status(self, data: Mapping[str, Any]) -> bool:
        if not isinstance(data, Mapping) or not data:
            return False
        try:
            serialized = json.dumps(dict(data), ensure_ascii=False)
        except (TypeError, ValueError):
            return False

        def _impl(s: Session) -> bool:
            state = self._ensure_state_in_tx(s)
            now = utcnow()
            state.last_status_json = serialized
            state.last_status_at = now
            state.updated_at = now
            return True

        return bool(
            self.db.run_tx(
                _impl, keys=("td:status",), retries=4
            )
        )

    def get_status(self) -> TdStatusSnapshot:
        with self.db.session() as s:
            state = s.get(TdScreenState, 1)
            if state is None or not state.last_status_json:
                return TdStatusSnapshot(data=None, received_at=None)
            try:
                data = json.loads(state.last_status_json)
                if not isinstance(data, dict):
                    data = None
            except Exception:
                data = None
            return TdStatusSnapshot(
                data=data, received_at=state.last_status_at
            )
