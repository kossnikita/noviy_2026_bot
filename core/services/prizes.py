from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.db import Db
from core.errors import ServiceError
from core.models import Prize, PrizeWin
from core.services.common import utcnow
from core.sqlutil import insert_and_return_scalar

logger = logging.getLogger("core.services.prizes")

# ---------------------------------------------------------------------------
# Prizes and wins
# ---------------------------------------------------------------------------

_PRIZE_NAME_RE = re.compile(r"^[a-z0-9_]+$")


def validate_prize_name(name: str) -> str:
    v = (name or "").strip()
    if not v:
        raise ServiceError(422, "name must not be empty")
    if len(v) > 64:
        raise ServiceError(422, "name is too long")
    if not _PRIZE_NAME_RE.fullmatch(v):
        raise ServiceError(422, "name must match ^[a-z0-9_]+$")
    return v


def validate_prize_title(title: str) -> str:
    v = (title or "").strip()
    if not v:
        raise ServiceError(422, "title must not be empty")
    if len(v) > 128:
        raise ServiceError(422, "title is too long")
    return v


class PrizeService:
    def __init__(self, db: Db):
        self.db = db

    def list_wins(
        self, limit: int = 200, offset: int = 0
    ) -> list[tuple[PrizeWin, Prize]]:
        with self.db.session() as s:
            stmt = (
                select(PrizeWin, Prize)
                .join(Prize, Prize.name == PrizeWin.prize_name)
                .order_by(PrizeWin.won_at.desc(), PrizeWin.id.desc())
                .limit(int(limit))
                .offset(int(offset))
            )
            return [(w, p) for (w, p) in s.execute(stmt).all()]

    def list_wins_by_user(
        self, user_id: int, limit: int = 200, offset: int = 0
    ) -> list[tuple[PrizeWin, Prize]]:
        with self.db.session() as s:
            stmt = (
                select(PrizeWin, Prize)
                .join(Prize, Prize.name == PrizeWin.prize_name)
                .where(PrizeWin.user_id == int(user_id))
                .order_by(PrizeWin.won_at.desc(), PrizeWin.id.desc())
                .limit(int(limit))
                .offset(int(offset))
            )
            return [(w, p) for (w, p) in s.execute(stmt).all()]

    def count_wins(self) -> int:
        with self.db.session() as s:
            return int(s.scalar(select(func.count()).select_from(PrizeWin)) or 0)

    def create_wins(
        self, wins: list[dict[str, Any]]
    ) -> list[tuple[PrizeWin, Prize]]:
        if not wins:
            raise ServiceError(422, "wins must not be empty")
        now_dt = utcnow()
        validated: list[tuple[int, str, Optional[datetime]]] = []
        for w in wins:
            prize_name = validate_prize_name(str(w.get("prize_name") or ""))
            validated.append(
                (
                    int(w["user_id"]),
                    prize_name,
                    w.get("won_at"),
                )
            )
        lock_keys = tuple(f"prize:{name}" for name in {v[1] for v in validated})

        def _impl(s: Session) -> list[tuple[PrizeWin, Prize]]:
            prizes: dict[str, Prize] = {}
            for _uid, prize_name, _won in validated:
                if prize_name in prizes:
                    continue
                prize = s.scalar(select(Prize).where(Prize.name == prize_name))
                if prize is None:
                    raise ServiceError(404, f"Unknown prize: {prize_name}")
                prizes[prize_name] = prize
            created: list[tuple[PrizeWin, Prize]] = []
            for uid, prize_name, won_at in validated:
                win = PrizeWin(
                    user_id=uid,
                    prize_name=prize_name,
                    won_at=won_at or now_dt,
                )
                s.add(win)
                s.flush()
                created.append((win, prizes[prize_name]))
            return created

        return self.db.run_tx(_impl, keys=lock_keys, retries=4)

    def list_prizes(self, limit: int = 500, offset: int = 0) -> list[Prize]:
        with self.db.session() as s:
            stmt = (
                select(Prize)
                .order_by(Prize.id.asc())
                .limit(int(limit))
                .offset(int(offset))
            )
            return list(s.scalars(stmt).all())

    def create_prize(self, name: str, title: str) -> Prize:
        key = validate_prize_name(name)
        title_v = validate_prize_title(title)

        def _impl(s: Session) -> Prize:
            row_id = insert_and_return_scalar(
                s,
                Prize,
                {"name": key, "title": title_v},
                column=Prize.id,
                index_elements=["name"],
            )
            if row_id is None:
                raise ServiceError(409, "Prize already exists")
            row = s.get(Prize, row_id)
            if row is None:
                raise ServiceError(500, "Failed to create prize")
            return row

        return self.db.run_tx(_impl, keys=(f"prize:{key}",), retries=4)

    def get_prize(self, name: str) -> Prize:
        key = validate_prize_name(name)
        with self.db.session() as s:
            p = s.scalar(select(Prize).where(Prize.name == key))
            if p is None:
                raise ServiceError(404, "Prize not found")
            return p

    def update_prize(self, name: str, title: str) -> Prize:
        key = validate_prize_name(name)
        title_v = validate_prize_title(title)

        def _impl(s: Session) -> Prize:
            p = s.scalar(select(Prize).where(Prize.name == key))
            if p is None:
                raise ServiceError(404, "Prize not found")
            p.title = title_v
            return p

        return self.db.run_tx(_impl, keys=(f"prize:{key}",), retries=4)

    def delete_prize(self, name: str) -> int:
        key = validate_prize_name(name)
        try:
            def _impl(s: Session) -> int:
                p = s.scalar(select(Prize).where(Prize.name == key))
                if p is None:
                    return 0
                s.delete(p)
                s.flush()
                return 1

            return self.db.run_tx(_impl, keys=(f"prize:{key}",), retries=4)
        except IntegrityError:
            raise ServiceError(409, "Prize has existing wins")
