from __future__ import annotations

import logging
import random
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from core.constants import OutboxJobKind
from core.db import Db
from core.errors import ServiceError
from core.models import Voucher
from core.services.common import utcnow
from core.services.outbox import enqueue_delivery_job_in_tx
from core.sqlutil import insert_and_return_scalar

logger = logging.getLogger("core.services.vouchers")

# ---------------------------------------------------------------------------
# Vouchers
# ---------------------------------------------------------------------------


class VoucherService:
    def __init__(self, db: Db):
        self.db = db

    def _generate_code(self) -> str:
        return f"{random.randint(0, 9999):04d}"

    def _validate_total_games(self, total_games: int) -> int:
        try:
            v = int(total_games)
        except Exception:
            raise ServiceError(422, "total_games must be >= 1")
        if v < 1:
            raise ServiceError(422, "total_games must be >= 1")
        return v

    def issue_voucher(
        self,
        user_id: int,
        issued_by: Optional[int] = None,
        total_games: int = 1,
    ) -> Voucher:
        total = self._validate_total_games(total_games)
        user_id_int = int(user_id)
        issued_by_int = int(issued_by) if issued_by is not None else None

        for _attempt in range(64):
            code = self._generate_code()

            def _impl(s: Session) -> Optional[Voucher]:
                row_id = insert_and_return_scalar(
                    s,
                    Voucher,
                    {
                        "code": code,
                        "user_id": user_id_int,
                        "issued_by": issued_by_int,
                        "use_count": 0,
                        "total_games": total,
                    },
                    column=Voucher.id,
                    index_elements=["code"],
                )
                if row_id is None:
                    return None
                enqueue_delivery_job_in_tx(
                    s,
                    kind=OutboxJobKind.VOUCHER_DM.value,
                    dedup_key=f"voucher:{row_id}:{user_id_int}",
                    payload={
                        "voucher_id": int(row_id),
                        "user_id": user_id_int,
                        "code": code,
                    },
                )
                return s.get(Voucher, row_id)

            voucher = self.db.run_tx(_impl, retries=4)
            if voucher is not None:
                logger.info(
                    "Issued voucher id=%s code=%s user_id=%s total_games=%s",
                    voucher.id,
                    voucher.code,
                    user_id_int,
                    total,
                )
                return voucher

        raise ServiceError(409, "Failed to generate unique voucher code")

    def list_vouchers(
        self,
        *,
        limit: int = 200,
        offset: int = 0,
        active_only: bool = False,
        user_id: Optional[int] = None,
        code: Optional[str] = None,
    ) -> list[Voucher]:
        with self.db.session() as s:
            stmt = (
                select(Voucher)
                .order_by(Voucher.id.desc())
                .limit(int(limit))
                .offset(int(offset))
            )
            if active_only:
                stmt = stmt.where(Voucher.use_count < Voucher.total_games)
            if user_id is not None:
                stmt = stmt.where(Voucher.user_id == int(user_id))
            if code is not None:
                stmt = stmt.where(Voucher.code == str(code).strip())
            return list(s.scalars(stmt).all())

    def get_voucher(self, voucher_id: int) -> Optional[Voucher]:
        with self.db.session() as s:
            return s.get(Voucher, int(voucher_id))

    def set_voucher_count(
        self,
        voucher_id: int,
        *,
        add: Optional[int] = None,
        decrease: Optional[int] = None,
        set_value: Optional[int] = None,
    ) -> Voucher:
        if add is None and decrease is None and set_value is None:
            raise ServiceError(422, "No count update provided")

        def _impl(s: Session) -> Voucher:
            v = s.get(Voucher, int(voucher_id))
            if v is None:
                raise ServiceError(404, "Voucher not found")
            new_total = int(v.total_games)
            if add is not None:
                new_total += int(add)
            elif decrease is not None:
                new_total -= int(decrease)
            elif set_value is not None:
                new_total = int(set_value)
            if new_total < 1:
                raise ServiceError(422, "total_games must be >= 1")
            if new_total < int(v.use_count):
                raise ServiceError(
                    422, "total_games must be >= use_count"
                )
            v.total_games = new_total
            return v

        return self.db.run_tx(
            _impl, keys=(f"voucher:{int(voucher_id)}",), retries=4
        )

    def play_game(self, voucher_id: int) -> Voucher:
        now_dt = utcnow()

        def _impl(s: Session) -> Voucher:
            updated_id = s.execute(
                update(Voucher)
                .where(
                    Voucher.id == int(voucher_id),
                    Voucher.use_count < Voucher.total_games,
                )
                .values(
                    use_count=Voucher.use_count + 1,
                    used_at=now_dt,
                )
                .returning(Voucher.id)
            ).scalar_one_or_none()
            if updated_id is None:
                if s.get(Voucher, int(voucher_id)) is None:
                    raise ServiceError(404, "Voucher not found")
                raise ServiceError(400, "Voucher has no remaining games")
            v = s.get(Voucher, int(voucher_id))
            if v is None:
                raise ServiceError(500, "Failed to update voucher")
            return v

        return self.db.run_tx(
            _impl, keys=(f"voucher:{int(voucher_id)}",), retries=4
        )


