from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Optional

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from core.constants import SettingKey
from core.db import Db
from core.errors import ServiceError
from core.models import Blacklist, User
from core.services.common import normalize_username, setting_value, utcnow
from core.sqlutil import insert_and_return_scalar, insert_on_conflict_do_nothing

logger = logging.getLogger("core.services.users")


@dataclass(frozen=True)
class UserCounts:
    total: int
    admins: int
    banned: int


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------


class UserService:
    def __init__(self, db: Db):
        self.db = db

    def register_user(
        self,
        user_id: int,
        username: Optional[str],
        first_name: Optional[str],
        last_name: Optional[str],
        *,
        is_admin: bool = False,
    ) -> str:
        """Atomically register or refresh a user.

        Returns one of: ``registered``, ``exists``, ``blacklisted``, ``closed``.
        """
        norm = normalize_username(username)
        keys = [f"user:{int(user_id)}"]
        if norm:
            keys.append(f"username:{norm}")

        def _impl(s: Session) -> str:
            existing = s.get(User, int(user_id))
            if existing is not None:
                existing.username = username
                existing.first_name = first_name
                existing.last_name = last_name
                existing.last_active = utcnow()
                if is_admin and not existing.is_admin:
                    existing.is_admin = True
                return "exists"

            if norm and s.get(Blacklist, norm) is not None:
                row = insert_on_conflict_do_nothing(
                    s,
                    User,
                    {
                        "id": int(user_id),
                        "username": username,
                        "first_name": first_name,
                        "last_name": last_name,
                        "is_admin": False,
                        "is_blacklisted": True,
                        "last_active": utcnow(),
                    },
                    index_elements=["id"],
                    returning=User.id,
                ).scalar_one_or_none()
                if row is None:
                    return "exists"
                return "blacklisted"

            allow = (setting_value(s, SettingKey.ALLOW_NEW_USERS, "1") or "1") == "1"
            if not allow:
                return "closed"

            row = insert_on_conflict_do_nothing(
                s,
                User,
                {
                    "id": int(user_id),
                    "username": username,
                    "first_name": first_name,
                    "last_name": last_name,
                    "is_admin": bool(is_admin),
                    "is_blacklisted": False,
                    "last_active": utcnow(),
                },
                index_elements=["id"],
                returning=User.id,
            ).scalar_one_or_none()
            if row is None:
                return "exists"
            return "registered"

        result = self.db.run_tx(_impl, keys=keys, retries=4)
        logger.info(
            "register_user id=%s username=%s result=%s",
            user_id,
            username,
            result,
        )
        return result

    def record_seen_user(
        self,
        user_id: int,
        username: Optional[str],
        first_name: Optional[str],
        last_name: Optional[str],
    ) -> str:
        """Ensure a user observed by the bot exists in the database.

        Unlike ``register_user`` this ignores ``ALLOW_NEW_USERS``: every seen
        user is recorded. Blacklisted usernames are marked accordingly.
        Returns one of: ``registered``, ``exists``, ``blacklisted``.
        """
        norm = normalize_username(username)
        keys = [f"user:{int(user_id)}"]
        if norm:
            keys.append(f"username:{norm}")

        def _impl(s: Session) -> str:
            existing = s.get(User, int(user_id))
            if existing is not None:
                existing.username = username
                existing.first_name = first_name
                existing.last_name = last_name
                existing.last_active = utcnow()
                return "exists"

            blacklisted = bool(norm and s.get(Blacklist, norm) is not None)
            row = insert_on_conflict_do_nothing(
                s,
                User,
                {
                    "id": int(user_id),
                    "username": username,
                    "first_name": first_name,
                    "last_name": last_name,
                    "is_admin": False,
                    "is_blacklisted": blacklisted,
                    "last_active": utcnow(),
                },
                index_elements=["id"],
                returning=User.id,
            ).scalar_one_or_none()
            if row is None:
                return "exists"
            return "blacklisted" if blacklisted else "registered"

        result = self.db.run_tx(_impl, keys=keys, retries=4)
        if result != "exists":
            logger.info(
                "record_seen_user id=%s username=%s result=%s",
                user_id,
                username,
                result,
            )
        return result

    def update_profile(
        self,
        user_id: int,
        username: Optional[str],
        first_name: Optional[str],
        last_name: Optional[str],
    ) -> None:
        def _impl(s: Session) -> None:
            res = s.execute(
                update(User)
                .where(User.id == int(user_id))
                .values(
                    username=username,
                    first_name=first_name,
                    last_name=last_name,
                    last_active=utcnow(),
                )
            )
            _ = res

        self.db.run_tx(_impl, retries=3)

    def exists(self, user_id: int) -> bool:
        with self.db.session() as s:
            return s.get(User, int(user_id)) is not None

    def get(self, user_id: int) -> Optional[User]:
        with self.db.session() as s:
            return s.get(User, int(user_id))

    def is_admin(self, user_id: int) -> bool:
        with self.db.session() as s:
            user = s.get(User, int(user_id))
            return bool(user is not None and user.is_admin)

    def is_active_admin(self, user_id: int) -> bool:
        with self.db.session() as s:
            user = s.get(User, int(user_id))
            return bool(
                user is not None and user.is_admin and not user.is_blacklisted
            )

    def list_admin_ids(self) -> list[int]:
        with self.db.session() as s:
            stmt = (
                select(User.id)
                .where(User.is_admin.is_(True))
                .order_by(User.id)
            )
            return [int(uid) for uid in s.scalars(stmt)]

    def list_users(self, limit: int = 100, offset: int = 0) -> list[User]:
        with self.db.session() as s:
            stmt = select(User).order_by(User.id).limit(int(limit)).offset(int(offset))
            return list(s.scalars(stmt))

    def search_users(
        self, query: str = "", *, limit: int = 50, offset: int = 0
    ) -> tuple[list[User], int]:
        limit_value = max(1, min(int(limit), 200))
        offset_value = max(0, int(offset))
        text = (query or "").strip()
        needles: set[str] = set()
        id_value: Optional[int] = None
        if text:
            needles = {text.casefold()}
            uname = normalize_username(text)
            if uname:
                needles.add(uname.casefold())
            if text.isdigit():
                try:
                    parsed_id = int(text)
                    if 0 < parsed_id <= 2**63 - 1:
                        id_value = parsed_id
                except ValueError:
                    id_value = None
        with self.db.session() as s:
            dialect = s.get_bind().dialect.name
            if text and dialect == "sqlite":
                rows = list(s.scalars(select(User).order_by(User.id.asc())))

                def _matches(user: User) -> bool:
                    if id_value is not None and int(user.id) == id_value:
                        return True
                    fields = (
                        user.username or "",
                        user.first_name or "",
                        user.last_name or "",
                        f"{user.first_name or ''} {user.last_name or ''}",
                    )
                    folded = [value.casefold() for value in fields]
                    return any(
                        needle in value
                        for needle in needles
                        for value in folded
                    )

                matched = [user for user in rows if _matches(user)]
                page = matched[
                    offset_value : offset_value + limit_value
                ]
                return page, len(matched)
            conditions = []
            if text:
                full_name = func.lower(
                    func.coalesce(User.first_name, "")
                    + " "
                    + func.coalesce(User.last_name, "")
                )
                or_parts = []
                for needle in needles:
                    escaped = (
                        needle.replace("\\", "\\\\")
                        .replace("%", "\\%")
                        .replace("_", "\\_")
                    )
                    pattern = f"%{escaped}%"
                    or_parts.extend(
                        [
                            func.lower(
                                func.coalesce(User.username, "")
                            ).like(pattern, escape="\\"),
                            func.lower(
                                func.coalesce(User.first_name, "")
                            ).like(pattern, escape="\\"),
                            func.lower(
                                func.coalesce(User.last_name, "")
                            ).like(pattern, escape="\\"),
                            full_name.like(pattern, escape="\\"),
                        ]
                    )
                if id_value is not None:
                    or_parts.append(User.id == id_value)
                conditions.append(or_(*or_parts))
            count_stmt = select(func.count()).select_from(User)
            stmt = select(User)
            if conditions:
                count_stmt = count_stmt.where(*conditions)
                stmt = stmt.where(*conditions)
            total = int(s.scalar(count_stmt) or 0)
            stmt = (
                stmt.order_by(User.id.asc())
                .limit(limit_value)
                .offset(offset_value)
            )
            return list(s.scalars(stmt)), total

    def counts(self) -> UserCounts:
        with self.db.session() as s:
            total = int(
                s.scalar(select(func.count()).select_from(User)) or 0
            )
            admins = int(
                s.scalar(
                    select(func.count())
                    .select_from(User)
                    .where(User.is_admin.is_(True))
                )
                or 0
            )
            banned = int(
                s.scalar(
                    select(func.count())
                    .select_from(User)
                    .where(User.is_blacklisted.is_(True))
                )
                or 0
            )
        return UserCounts(total=total, admins=admins, banned=banned)

    def create_user(
        self,
        *,
        user_id: int,
        username: Optional[str],
        first_name: Optional[str],
        last_name: Optional[str],
        is_admin: bool,
        is_blacklisted: bool,
    ) -> User:
        def _impl(s: Session) -> User:
            row_id = insert_and_return_scalar(
                s,
                User,
                {
                    "id": int(user_id),
                    "username": username,
                    "first_name": first_name,
                    "last_name": last_name,
                    "is_admin": bool(is_admin),
                    "is_blacklisted": bool(is_blacklisted),
                },
                column=User.id,
                index_elements=["id"],
            )
            if row_id is None:
                raise ServiceError(409, "User already exists")
            row = s.get(User, int(user_id))
            if row is None:
                raise ServiceError(500, "Failed to create user")
            return row

        return self.db.run_tx(_impl, keys=(f"user:{int(user_id)}",), retries=3)

    def update_user(
        self,
        user_id: int,
        *,
        username: Any = ...,
        first_name: Any = ...,
        last_name: Any = ...,
        is_admin: Any = ...,
        is_blacklisted: Any = ...,
    ) -> User:
        def _impl(s: Session) -> User:
            obj = s.get(User, int(user_id))
            if obj is None:
                raise ServiceError(404, "User not found")
            if username is not ... and username is not None:
                obj.username = username
            if first_name is not ... and first_name is not None:
                obj.first_name = first_name
            if last_name is not ... and last_name is not None:
                obj.last_name = last_name
            if is_admin is not ... and is_admin is not None:
                obj.is_admin = bool(is_admin)
            if is_blacklisted is not ... and is_blacklisted is not None:
                obj.is_blacklisted = bool(is_blacklisted)
            obj.last_active = utcnow()
            return obj

        return self.db.run_tx(_impl, keys=(f"user:{int(user_id)}",), retries=3)

    def update_user_fields(
        self,
        user_id: int,
        *,
        username: Any = ...,
        first_name: Any = ...,
        last_name: Any = ...,
        is_admin: Any = ...,
        is_blacklisted: Any = ...,
        actor_id: Optional[int] = None,
    ) -> User:
        uid = int(user_id)
        actor = int(actor_id) if actor_id is not None else None
        if actor is not None and actor == uid:
            if is_admin is False:
                raise ServiceError(
                    409, "Нельзя снять права администратора с себя"
                )
            if is_blacklisted is True:
                raise ServiceError(409, "Нельзя заблокировать себя")

        def _impl(s: Session) -> User:
            obj = s.get(User, uid)
            if obj is None:
                raise ServiceError(404, "User not found")
            if username is not ...:
                obj.username = username
            if first_name is not ...:
                obj.first_name = first_name
            if last_name is not ...:
                obj.last_name = last_name
            if is_admin is not ...:
                obj.is_admin = bool(is_admin)
            if is_blacklisted is not ...:
                obj.is_blacklisted = bool(is_blacklisted)
            obj.last_active = utcnow()
            return obj

        return self.db.run_tx(
            _impl, keys=(f"user:{uid}",), retries=3
        )

    def delete_user(self, user_id: int) -> None:
        def _impl(s: Session) -> None:
            obj = s.get(User, int(user_id))
            if obj is None:
                raise ServiceError(404, "User not found")
            s.delete(obj)

        self.db.run_tx(_impl, keys=(f"user:{int(user_id)}",), retries=3)

    def set_blacklisted(self, user_id: int, value: bool) -> None:
        def _impl(s: Session) -> None:
            s.execute(
                update(User)
                .where(User.id == int(user_id))
                .values(is_blacklisted=bool(value))
            )

        self.db.run_tx(_impl, retries=3)
        logger.info("User id=%s blacklisted=%s", user_id, value)

    def blacklist_by_username(self, username: str) -> int:
        uname = normalize_username(username)
        if not uname:
            return 0

        def _impl(s: Session) -> int:
            res = s.execute(
                update(User)
                .where(func.lower(User.username) == uname)
                .values(is_blacklisted=True, last_active=utcnow())
            )
            return int(getattr(res, "rowcount", 0) or 0)

        return self.db.run_tx(_impl, keys=(f"username:{uname}",), retries=4)

    def touch_activity(self, user_id: int) -> None:
        def _impl(s: Session) -> None:
            s.execute(
                update(User)
                .where(User.id == int(user_id))
                .values(last_active=utcnow())
            )

        self.db.run_tx(_impl, retries=3)

    def get_activity(self, user_id: int) -> Optional[tuple[datetime, datetime]]:
        with self.db.session() as s:
            u = s.get(User, int(user_id))
            if u is None:
                return None
            return (u.registered_at, u.last_active)

    def count(self) -> int:
        with self.db.session() as s:
            return int(s.scalar(select(func.count()).select_from(User)) or 0)

    def all_ids(self) -> Iterable[int]:
        with self.db.session() as s:
            for uid in s.scalars(select(User.id)):
                yield int(uid)


