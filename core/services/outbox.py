from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Iterable, Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from core.constants import OutboxJobStatus
from core.db import Db
from core.models import DeliveryJob
from core.services.common import utcnow
from core.sqlutil import insert_and_return_scalar

logger = logging.getLogger("core.services.outbox")

# ---------------------------------------------------------------------------
# Delivery outbox
# ---------------------------------------------------------------------------


@dataclass
class DeliveryJobData:
    id: int
    kind: str
    dedup_key: str
    payload: dict[str, Any]
    attempts: int
    claimed_at: Optional[datetime]
    lease_until: Optional[datetime]


class OutboxService:
    def __init__(self, db: Db):
        self.db = db

    def enqueue(
        self,
        *,
        kind: str,
        dedup_key: str,
        payload: dict[str, Any],
        available_at: Optional[datetime] = None,
    ) -> bool:
        def _impl(s: Session) -> bool:
            row_id = insert_and_return_scalar(
                s,
                DeliveryJob,
                {
                    "kind": kind,
                    "dedup_key": dedup_key,
                    "payload_json": json.dumps(payload, ensure_ascii=False),
                    "status": OutboxJobStatus.PENDING.value,
                    "attempts": 0,
                    "available_at": available_at or utcnow(),
                    "updated_at": utcnow(),
                },
                column=DeliveryJob.id,
                index_elements=["dedup_key"],
            )
            return row_id is not None

        return self.db.run_tx(_impl, retries=4)

    def _to_data(self, row: DeliveryJob) -> DeliveryJobData:
        try:
            payload = json.loads(row.payload_json or "{}")
            if not isinstance(payload, dict):
                payload = {}
        except Exception:
            payload = {}
        return DeliveryJobData(
            id=int(row.id),
            kind=row.kind,
            dedup_key=row.dedup_key,
            payload=payload,
            attempts=int(row.attempts or 0),
            claimed_at=row.claimed_at,
            lease_until=row.lease_until,
        )

    def claim_job(
        self,
        *,
        kinds: Optional[Iterable[str]] = None,
        lease_s: int = 60,
        now: Optional[datetime] = None,
    ) -> Optional[DeliveryJobData]:
        now_dt = now or utcnow()
        kind_list = list(kinds) if kinds else None

        def _impl(s: Session) -> Optional[DeliveryJobData]:
            cond = or_(
                (DeliveryJob.status == OutboxJobStatus.PENDING.value)
                & (DeliveryJob.available_at <= now_dt),
                (DeliveryJob.status == OutboxJobStatus.PROCESSING.value)
                & DeliveryJob.lease_until.is_not(None)
                & (DeliveryJob.lease_until <= now_dt),
            )
            stmt = (
                select(DeliveryJob)
                .where(cond)
                .order_by(DeliveryJob.id)
                .limit(1)
            )
            if kind_list:
                stmt = stmt.where(DeliveryJob.kind.in_(kind_list))
            if s.get_bind().dialect.name == "postgresql":
                stmt = stmt.with_for_update(skip_locked=True)
            row = s.scalar(stmt)
            if row is None:
                return None
            row.status = OutboxJobStatus.PROCESSING.value
            row.claimed_at = now_dt
            row.lease_until = now_dt + timedelta(seconds=int(lease_s))
            row.attempts = int(row.attempts or 0) + 1
            row.updated_at = now_dt
            return self._to_data(row)

        return self.db.run_tx(_impl, retries=4)

    def complete_job(
        self,
        job_id: int,
        *,
        on_complete: Optional[Callable[[Session], None]] = None,
    ) -> bool:
        def _impl(s: Session) -> bool:
            row = s.get(DeliveryJob, int(job_id))
            if row is None:
                return False
            if row.status == OutboxJobStatus.DONE:
                return True
            if on_complete is not None:
                on_complete(s)
            if row.status != OutboxJobStatus.CANCELLED:
                row.status = OutboxJobStatus.DONE.value
                row.lease_until = None
                row.claimed_at = None
                row.last_error = None
                row.updated_at = utcnow()
            return True

        return self.db.run_tx(_impl, keys=(f"delivery:{int(job_id)}",), retries=4)

    def fail_job(
        self,
        job_id: int,
        error: str,
        *,
        retry_delay_s: int = 10,
        max_attempts: int = 8,
    ) -> str:
        now_dt = utcnow()

        def _impl(s: Session) -> str:
            row = s.get(DeliveryJob, int(job_id))
            if row is None:
                return "missing"
            if row.status in {
                OutboxJobStatus.DONE,
                OutboxJobStatus.CANCELLED,
                OutboxJobStatus.DEAD,
            }:
                return row.status
            row.last_error = str(error)[:2000]
            row.updated_at = now_dt
            if int(row.attempts or 0) >= int(max_attempts):
                row.status = OutboxJobStatus.DEAD.value
                row.lease_until = None
                row.claimed_at = None
                return OutboxJobStatus.DEAD.value
            row.status = OutboxJobStatus.PENDING.value
            row.available_at = now_dt + timedelta(seconds=int(retry_delay_s))
            row.lease_until = None
            row.claimed_at = None
            return OutboxJobStatus.PENDING.value

        return self.db.run_tx(_impl, keys=(f"delivery:{int(job_id)}",), retries=4)

    def cancel_job(self, job_id: int) -> None:
        def _impl(s: Session) -> None:
            row = s.get(DeliveryJob, int(job_id))
            if row is not None and row.status not in {
                OutboxJobStatus.DONE,
                OutboxJobStatus.CANCELLED,
            }:
                row.status = OutboxJobStatus.CANCELLED.value
                row.lease_until = None
                row.updated_at = utcnow()

        self.db.run_tx(_impl, keys=(f"delivery:{int(job_id)}",), retries=4)

    def get_by_dedup(self, dedup_key: str) -> Optional[DeliveryJob]:
        with self.db.session() as s:
            return s.scalar(
                select(DeliveryJob).where(DeliveryJob.dedup_key == dedup_key)
            )


def enqueue_delivery_job_in_tx(
    s: Session,
    *,
    kind: str,
    dedup_key: str,
    payload: dict[str, Any],
) -> Optional[int]:
    return insert_and_return_scalar(
        s,
        DeliveryJob,
        {
            "kind": kind,
            "dedup_key": dedup_key,
            "payload_json": json.dumps(payload, ensure_ascii=False),
            "status": OutboxJobStatus.PENDING.value,
            "attempts": 0,
            "available_at": utcnow(),
            "updated_at": utcnow(),
        },
        column=DeliveryJob.id,
        index_elements=["dedup_key"],
    )


