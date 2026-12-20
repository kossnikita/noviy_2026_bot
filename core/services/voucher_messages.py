from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from core.db import Db
from core.errors import ServiceError
from core.models import Voucher, VoucherMessage
from core.services.common import utcnow

logger = logging.getLogger("core.services.voucher_messages")

# ---------------------------------------------------------------------------
# Voucher messages and cleanup
# ---------------------------------------------------------------------------


@dataclass
class CleanupCandidate:
    id: int
    user_id: int
    message_id: int
    voucher_code: str
    cleanup_attempts: int


class VoucherMessageService:
    def __init__(self, db: Db):
        self.db = db

    def create_message(
        self, *, user_id: int, voucher_code: str, message_id: int
    ) -> VoucherMessage:
        def _impl(s: Session) -> VoucherMessage:
            msg = VoucherMessage(
                user_id=int(user_id),
                voucher_code=str(voucher_code).strip(),
                message_id=int(message_id),
            )
            s.add(msg)
            s.flush()
            return msg

        return self.db.run_tx(_impl, retries=4)

    def insert_message_in_tx(
        self, s: Session, *, user_id: int, voucher_code: str, message_id: int
    ) -> VoucherMessage:
        msg = VoucherMessage(
            user_id=int(user_id),
            voucher_code=str(voucher_code).strip(),
            message_id=int(message_id),
        )
        s.add(msg)
        return msg

    def list_messages(
        self,
        *,
        user_id: Optional[int] = None,
        voucher_code: Optional[str] = None,
        active_only: bool = True,
        limit: int = 200,
        offset: int = 0,
    ) -> list[VoucherMessage]:
        with self.db.session() as s:
            stmt = select(VoucherMessage).order_by(VoucherMessage.id.desc())
            if active_only:
                stmt = stmt.where(VoucherMessage.deleted_at.is_(None))
            if user_id is not None:
                stmt = stmt.where(VoucherMessage.user_id == int(user_id))
            if voucher_code is not None:
                stmt = stmt.where(
                    VoucherMessage.voucher_code
                    == str(voucher_code).strip()
                )
            stmt = stmt.limit(int(limit)).offset(int(offset))
            return list(s.scalars(stmt).all())

    def mark_deleted(self, record_id: int) -> None:
        def _impl(s: Session) -> None:
            msg = s.get(VoucherMessage, int(record_id))
            if msg is None:
                raise ServiceError(404, "Message record not found")
            if msg.deleted_at is None:
                msg.deleted_at = utcnow()

        self.db.run_tx(_impl, retries=4)

    def claim_next_cleanup(
        self,
        *,
        after_id: int = 0,
        lease_s: int = 60,
        now: Optional[datetime] = None,
    ) -> Optional[CleanupCandidate]:
        now_dt = now or utcnow()

        def _impl(s: Session) -> Optional[CleanupCandidate]:
            lease_ok = or_(
                VoucherMessage.cleanup_lease_until.is_(None),
                VoucherMessage.cleanup_lease_until <= now_dt,
            )
            voucher_missing_or_exhausted = or_(
                Voucher.id.is_(None),
                Voucher.use_count >= Voucher.total_games,
            )
            stmt = (
                select(VoucherMessage)
                .outerjoin(
                    Voucher,
                    (Voucher.code == VoucherMessage.voucher_code)
                    & (Voucher.user_id == VoucherMessage.user_id),
                )
                .where(
                    VoucherMessage.deleted_at.is_(None),
                    VoucherMessage.id > int(after_id),
                    lease_ok,
                    voucher_missing_or_exhausted,
                )
                .order_by(VoucherMessage.id)
                .limit(1)
            )
            if s.get_bind().dialect.name == "postgresql":
                stmt = stmt.with_for_update(
                    skip_locked=True, of=VoucherMessage
                )
            row = s.scalar(stmt)
            if row is None:
                return None
            if (
                row.cleanup_lease_until is not None
                and row.cleanup_lease_until > now_dt
            ):
                return None
            row.cleanup_claimed_at = now_dt
            row.cleanup_lease_until = now_dt + timedelta(seconds=int(lease_s))
            row.cleanup_attempts = int(row.cleanup_attempts or 0) + 1
            return CleanupCandidate(
                id=int(row.id),
                user_id=int(row.user_id),
                message_id=int(row.message_id),
                voucher_code=row.voucher_code,
                cleanup_attempts=int(row.cleanup_attempts),
            )

        return self.db.run_tx(_impl, retries=4)

    def mark_cleanup_deleted(self, record_id: int) -> bool:
        now_dt = utcnow()

        def _impl(s: Session) -> bool:
            row = s.get(VoucherMessage, int(record_id))
            if row is None:
                return False
            if row.deleted_at is None:
                row.deleted_at = now_dt
            row.cleanup_lease_until = None
            row.last_cleanup_error = None
            return True

        return self.db.run_tx(
            _impl, keys=(f"voucher-message:{int(record_id)}",), retries=4
        )

    def mark_cleanup_retry(
        self, record_id: int, error: str, retry_delay_s: int = 30
    ) -> None:
        now_dt = utcnow()

        def _impl(s: Session) -> None:
            row = s.get(VoucherMessage, int(record_id))
            if row is None or row.deleted_at is not None:
                return
            row.cleanup_lease_until = now_dt + timedelta(
                seconds=int(retry_delay_s)
            )
            row.last_cleanup_error = str(error)[:2000]

        self.db.run_tx(
            _impl, keys=(f"voucher-message:{int(record_id)}",), retries=4
        )


