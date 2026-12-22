from __future__ import annotations

import builtins
import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from core.db import Db
from core.errors import ServiceError
from core.models import Blacklist, User
from core.services.common import normalize_username, utcnow
from core.sqlutil import insert_and_return_scalar, insert_on_conflict_do_nothing

logger = logging.getLogger("core.services.blacklist")

# ---------------------------------------------------------------------------
# Blacklist
# ---------------------------------------------------------------------------


def _upsert_blacklist_tag(
    s: Session, tag_norm: str, note: Optional[str]
) -> None:
    row_id = insert_on_conflict_do_nothing(
        s,
        Blacklist,
        {"tag": tag_norm, "note": note},
        index_elements=["tag"],
        returning=Blacklist.tag,
    ).scalar_one_or_none()
    if row_id is None:
        s.execute(
            update(Blacklist)
            .where(Blacklist.tag == tag_norm)
            .values(note=note)
        )


class BlacklistService:
    def __init__(self, db: Db):
        self.db = db

    def add(self, tag: str, note: Optional[str] = None) -> None:
        tag_norm = normalize_username(tag)
        if not tag_norm:
            return

        def _impl(s: Session) -> None:
            _upsert_blacklist_tag(s, tag_norm, note)

        self.db.run_tx(_impl, keys=(f"username:{tag_norm}",), retries=4)
        logger.info("Blacklist add tag=@%s", tag_norm)

    def add_with_user_mark(self, tag: str, note: Optional[str] = None) -> int:
        """Upsert blacklist tag and mark matching users in one transaction."""
        tag_norm = normalize_username(tag)
        if not tag_norm:
            return 0

        def _impl(s: Session) -> int:
            _upsert_blacklist_tag(s, tag_norm, note)
            res = s.execute(
                update(User)
                .where(func.lower(User.username) == tag_norm)
                .values(is_blacklisted=True, last_active=utcnow())
            )
            return int(getattr(res, "rowcount", 0) or 0)

        updated = self.db.run_tx(_impl, keys=(f"username:{tag_norm}",), retries=4)
        logger.info("Blacklist add tag=@%s updated_users=%s", tag_norm, updated)
        return updated

    def remove(self, tag: str) -> None:
        tag_norm = normalize_username(tag)
        if not tag_norm:
            return

        def _impl(s: Session) -> None:
            s.execute(delete(Blacklist).where(Blacklist.tag == tag_norm))

        self.db.run_tx(_impl, keys=(f"username:{tag_norm}",), retries=4)
        logger.info("Blacklist remove tag=@%s", tag_norm)

    def list(self) -> builtins.list[tuple[str, Optional[str], datetime]]:
        with self.db.session() as s:
            stmt = select(
                Blacklist.tag, Blacklist.note, Blacklist.created_at
            ).order_by(Blacklist.created_at.desc())
            return [(t, n, c) for t, n, c in s.execute(stmt).all()]

    def list_entries(self, limit: int = 100, offset: int = 0) -> builtins.list[Blacklist]:
        with self.db.session() as s:
            stmt = (
                select(Blacklist)
                .order_by(Blacklist.created_at.desc())
                .limit(int(limit))
                .offset(int(offset))
            )
            return list(s.scalars(stmt))

    def get(self, tag: str) -> Optional[Blacklist]:
        key = normalize_username(tag)
        with self.db.session() as s:
            return s.get(Blacklist, key)

    def matches(self, username: Optional[str]) -> bool:
        if not username:
            return False
        uname = normalize_username(username)
        if not uname:
            return False
        with self.db.session() as s:
            return s.get(Blacklist, uname) is not None

    def create(self, tag: str, note: Optional[str]) -> Blacklist:
        key = normalize_username(tag)

        def _impl(s: Session) -> Blacklist:
            row_id = insert_and_return_scalar(
                s,
                Blacklist,
                {"tag": key, "note": note},
                column=Blacklist.tag,
                index_elements=["tag"],
            )
            if row_id is None:
                raise ServiceError(409, "Tag already exists")
            row = s.get(Blacklist, key)
            if row is None:
                raise ServiceError(500, "Failed to create tag")
            return row

        return self.db.run_tx(_impl, keys=(f"username:{key}",), retries=3)

    def update(self, tag: str, note: Optional[str]) -> Blacklist:
        key = normalize_username(tag)

        def _impl(s: Session) -> Blacklist:
            obj = s.get(Blacklist, key)
            if obj is None:
                raise ServiceError(404, "Tag not found")
            if note is not None:
                obj.note = note
            return obj

        return self.db.run_tx(_impl, keys=(f"username:{key}",), retries=3)

    def delete(self, tag: str) -> None:
        key = normalize_username(tag)

        def _impl(s: Session) -> None:
            obj = s.get(Blacklist, key)
            if obj is None:
                raise ServiceError(404, "Tag not found")
            s.delete(obj)

        self.db.run_tx(_impl, keys=(f"username:{key}",), retries=3)


