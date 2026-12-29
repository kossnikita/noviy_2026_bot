from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from core.db import Db
from core.errors import ServiceError
from core.models import (
    CollectionParticipant,
    GuestPayment,
    GuestPaymentUiMessage,
    PaymentCollection,
    User,
)
from core.services.common import utcnow
from core.services.guest_payments.collections import collection_user_key

MAX_UI_DELETE_ATTEMPTS = 3


@dataclass(frozen=True)
class GuestPaymentRecordResult:
    status: str
    payment: Optional[GuestPayment] = None

    @property
    def created(self) -> bool:
        return self.status == "created"

    @property
    def already_paid(self) -> bool:
        return self.status == "already_paid"


@dataclass(frozen=True)
class AttachSecondUserResult:
    status: str
    payment: Optional[GuestPayment] = None

    @property
    def ok(self) -> bool:
        return self.status in {"attached", "already_attached"}


@dataclass(frozen=True)
class GuestPaymentSummary:
    unique_payers: int
    totals_minor: dict[str, int]
    anonymous_halves: int
    payments_count: int

    @property
    def totals(self) -> dict[str, int]:
        return dict(self.totals_minor)

    @property
    def totals_by_currency(self) -> dict[str, int]:
        return dict(self.totals_minor)

    @property
    def total_minor(self) -> int:
        return sum(int(value) for value in self.totals_minor.values())

    @property
    def unique_payers_count(self) -> int:
        return self.unique_payers

    @property
    def anonymous_halves_count(self) -> int:
        return self.anonymous_halves

    def __getitem__(self, key: str):
        return getattr(self, key)


def _ui_key(chat_id: int, message_id: int) -> str:
    return f"guest_payment:ui:{int(chat_id)}:{int(message_id)}"


def _active_payments_subquery(collection_id: int):
    return select(GuestPayment).where(
        GuestPayment.collection_id == int(collection_id),
        GuestPayment.cancelled_at.is_(None),
    )


class GuestPaymentService:
    def __init__(self, db: Db):
        self.db = db

    # ------------------------------------------------------------------
    # Payments
    # ------------------------------------------------------------------
    def record_payment(
        self,
        collection_id: int,
        user_id: int,
        amount_minor: int,
        currency: str,
        guests_covered: int = 1,
        source: str = "pdf",
        payer_details: Optional[str] = None,
        created_by: Optional[int] = None,
    ) -> GuestPaymentRecordResult:
        cid = int(collection_id)
        uid = int(user_id)
        amount = int(amount_minor)
        cur = str(currency or "").strip().upper()
        guests = int(guests_covered)
        src = str(source or "").strip().lower()
        if amount <= 0:
            raise ServiceError(400, "Amount must be positive")
        if len(cur) != 3:
            raise ServiceError(400, "Currency code must be 3 letters")
        if guests not in (1, 2):
            raise ServiceError(400, "guests_covered must be 1 or 2")
        if src not in {"pdf", "manual"}:
            raise ServiceError(400, "Unknown payment source")

        def _impl(s: Session) -> GuestPaymentRecordResult:
            if s.get(PaymentCollection, cid) is None:
                raise ServiceError(404, "Сбор не найден")
            if s.get(CollectionParticipant, (cid, uid)) is None:
                raise ServiceError(409, "Пользователь не участвует в сборе")
            existing = s.scalar(
                select(GuestPayment)
                .where(
                    GuestPayment.collection_id == cid,
                    GuestPayment.cancelled_at.is_(None),
                    or_(
                        GuestPayment.user_id == uid,
                        GuestPayment.second_user_id == uid,
                    ),
                )
                .order_by(GuestPayment.id)
                .limit(1)
            )
            if existing is not None:
                return GuestPaymentRecordResult("already_paid", existing)
            row = GuestPayment(
                collection_id=cid,
                user_id=uid,
                second_user_id=None,
                amount_minor=amount,
                currency=cur,
                guests_covered=guests,
                source=src,
                payer_details=payer_details,
                created_by=(
                    int(created_by) if created_by is not None else None
                ),
                created_at=utcnow(),
            )
            s.add(row)
            s.flush()
            return GuestPaymentRecordResult("created", row)

        return self.db.run_tx(
            _impl,
            keys=(collection_user_key(cid, uid),),
            retries=4,
        )

    def attach_second_user(
        self, payment_id: int, second_user_id: int
    ) -> AttachSecondUserResult:
        pid = int(payment_id)
        uid = int(second_user_id)

        with self.db.session() as s:
            payment = s.get(GuestPayment, pid)
            if payment is None:
                return AttachSecondUserResult("not_found")
            cid = int(payment.collection_id)
            first_id = int(payment.user_id)
            old_second = payment.second_user_id

        keys = [
            collection_user_key(cid, first_id),
            collection_user_key(cid, uid),
        ]
        if old_second is not None:
            keys.append(collection_user_key(cid, int(old_second)))

        def _impl(s: Session) -> AttachSecondUserResult:
            payment = s.get(GuestPayment, pid)
            if payment is None:
                return AttachSecondUserResult("not_found")
            if payment.cancelled_at is not None:
                return AttachSecondUserResult("cancelled", payment)
            if int(payment.user_id) == uid:
                return AttachSecondUserResult("same_as_first", payment)
            if int(payment.guests_covered) != 2:
                return AttachSecondUserResult("not_group", payment)
            if (
                s.get(CollectionParticipant, (int(payment.collection_id), uid))
                is None
            ):
                return AttachSecondUserResult("not_participant", payment)
            if payment.second_user_id is not None:
                if int(payment.second_user_id) == uid:
                    return AttachSecondUserResult(
                        "already_attached", payment
                    )
                return AttachSecondUserResult("conflict", payment)

            existing = s.scalar(
                select(GuestPayment)
                .where(
                    GuestPayment.id != pid,
                    GuestPayment.collection_id
                    == int(payment.collection_id),
                    GuestPayment.cancelled_at.is_(None),
                    or_(
                        GuestPayment.user_id == uid,
                        GuestPayment.second_user_id == uid,
                    ),
                )
                .order_by(GuestPayment.id)
                .limit(1)
            )
            if existing is not None:
                return AttachSecondUserResult("already_paid", existing)
            payment.second_user_id = uid
            return AttachSecondUserResult("attached", payment)

        return self.db.run_tx(_impl, keys=tuple(keys), retries=4)

    def cancel_payment(
        self, payment_id: int, admin_id: Optional[int]
    ) -> Optional[GuestPayment]:
        pid = int(payment_id)

        with self.db.session() as s:
            payment = s.get(GuestPayment, pid)
            if payment is None or payment.cancelled_at is not None:
                return None
            cid = int(payment.collection_id)
            first_id = int(payment.user_id)
            second_id = payment.second_user_id

        keys = [collection_user_key(cid, first_id)]
        if second_id is not None:
            keys.append(collection_user_key(cid, int(second_id)))

        def _impl(s: Session) -> Optional[GuestPayment]:
            payment = s.get(GuestPayment, pid)
            if payment is None or payment.cancelled_at is not None:
                return None
            payment.cancelled_at = utcnow()
            payment.cancelled_by = (
                int(admin_id) if admin_id is not None else None
            )
            s.flush()
            return payment

        return self.db.run_tx(_impl, keys=tuple(keys), retries=4)

    def get_active_for_user(
        self, collection_id: int, user_id: int
    ) -> Optional[GuestPayment]:
        cid = int(collection_id)
        uid = int(user_id)
        with self.db.session() as s:
            return s.scalar(
                select(GuestPayment)
                .where(
                    GuestPayment.collection_id == cid,
                    GuestPayment.cancelled_at.is_(None),
                    or_(
                        GuestPayment.user_id == uid,
                        GuestPayment.second_user_id == uid,
                    ),
                )
                .order_by(GuestPayment.id)
                .limit(1)
            )

    def has_paid(self, collection_id: int, user_id: int) -> bool:
        return self.get_active_for_user(collection_id, user_id) is not None

    def get_payment(self, payment_id: int) -> Optional[GuestPayment]:
        with self.db.session() as s:
            return s.get(GuestPayment, int(payment_id))

    def list_active_payments(
        self, collection_id: int, limit: int = 10, offset: int = 0
    ) -> list[GuestPayment]:
        with self.db.session() as s:
            stmt = (
                select(GuestPayment)
                .where(
                    GuestPayment.collection_id == int(collection_id),
                    GuestPayment.cancelled_at.is_(None),
                )
                .order_by(
                    GuestPayment.created_at.desc(), GuestPayment.id.desc()
                )
                .limit(int(limit))
                .offset(int(offset))
            )
            return list(s.scalars(stmt))

    def count_active_payments(self, collection_id: int) -> int:
        with self.db.session() as s:
            stmt = (
                select(func.count())
                .select_from(GuestPayment)
                .where(
                    GuestPayment.collection_id == int(collection_id),
                    GuestPayment.cancelled_at.is_(None),
                )
            )
            return int(s.scalar(stmt) or 0)

    def summary(self, collection_id: int) -> GuestPaymentSummary:
        with self.db.session() as s:
            payments = list(
                s.scalars(_active_payments_subquery(collection_id))
            )
        payers: set[int] = set()
        totals: dict[str, int] = {}
        anonymous_halves = 0
        for payment in payments:
            payers.add(int(payment.user_id))
            if payment.second_user_id is not None:
                payers.add(int(payment.second_user_id))
            totals[payment.currency] = totals.get(payment.currency, 0) + int(
                payment.amount_minor
            )
            covered = int(payment.guests_covered)
            named = 1 + (1 if payment.second_user_id is not None else 0)
            anonymous_halves += max(0, covered - named)
        return GuestPaymentSummary(
            unique_payers=len(payers),
            totals_minor=totals,
            anonymous_halves=anonymous_halves,
            payments_count=len(payments),
        )

    # ------------------------------------------------------------------
    # Lists for admin UI
    # ------------------------------------------------------------------
    @staticmethod
    def _active_participant_ids_subquery(collection_id: int):
        cid = int(collection_id)
        first = select(GuestPayment.user_id.label("user_id")).where(
            GuestPayment.collection_id == cid,
            GuestPayment.cancelled_at.is_(None),
        )
        second = select(GuestPayment.second_user_id.label("user_id")).where(
            GuestPayment.collection_id == cid,
            GuestPayment.cancelled_at.is_(None),
            GuestPayment.second_user_id.is_not(None),
        )
        return first.union(second)

    @classmethod
    def _unpaid_filters(cls, collection_id: int):
        cid = int(collection_id)
        participant_ids = select(CollectionParticipant.user_id).where(
            CollectionParticipant.collection_id == cid
        )
        active_ids = cls._active_participant_ids_subquery(cid)
        return (
            User.id.in_(participant_ids),
            User.id.notin_(active_ids),
        )

    def count_unpaid(self, collection_id: int) -> int:
        return self.count_unpaid_users(collection_id)

    def list_unpaid(
        self, collection_id: int, limit: int = 10, offset: int = 0
    ) -> list[User]:
        return self.list_unpaid_users(
            collection_id, limit=limit, offset=offset
        )

    def count_unpaid_users(self, collection_id: int) -> int:
        with self.db.session() as s:
            stmt = (
                select(func.count())
                .select_from(User)
                .where(*self._unpaid_filters(collection_id))
            )
            return int(s.scalar(stmt) or 0)

    def list_unpaid_users(
        self, collection_id: int, limit: int = 10, offset: int = 0
    ) -> list[User]:
        with self.db.session() as s:
            stmt = (
                select(User)
                .where(*self._unpaid_filters(collection_id))
                .order_by(User.id)
                .limit(int(limit))
                .offset(int(offset))
            )
            return list(s.scalars(stmt))

    def list_all_unpaid_users(self, collection_id: int) -> list[User]:
        with self.db.session() as s:
            stmt = (
                select(User)
                .where(*self._unpaid_filters(collection_id))
                .order_by(User.id)
            )
            return list(s.scalars(stmt))

    # ------------------------------------------------------------------
    # Admin UI message tracking / cleanup
    # ------------------------------------------------------------------
    def track_ui_message(
        self, admin_id: int, chat_id: int, message_id: int, kind: str
    ) -> GuestPaymentUiMessage:
        aid = int(admin_id)
        cid = int(chat_id)
        mid = int(message_id)
        clean_kind = str(kind or "ui").strip()[:32] or "ui"

        def _impl(s: Session) -> GuestPaymentUiMessage:
            row = s.scalar(
                select(GuestPaymentUiMessage).where(
                    GuestPaymentUiMessage.chat_id == cid,
                    GuestPaymentUiMessage.message_id == mid,
                )
            )
            if row is None:
                row = GuestPaymentUiMessage(
                    admin_id=aid,
                    chat_id=cid,
                    message_id=mid,
                    kind=clean_kind,
                    attempts=0,
                    created_at=utcnow(),
                )
                s.add(row)
            else:
                row.admin_id = aid
                row.kind = clean_kind
            s.flush()
            return row

        return self.db.run_tx(
            _impl, keys=(_ui_key(cid, mid),), retries=4
        )

    def forget_ui_message(self, chat_id: int, message_id: int) -> bool:
        cid = int(chat_id)
        mid = int(message_id)

        def _impl(s: Session) -> bool:
            row = s.scalar(
                select(GuestPaymentUiMessage).where(
                    GuestPaymentUiMessage.chat_id == cid,
                    GuestPaymentUiMessage.message_id == mid,
                )
            )
            if row is None:
                return False
            s.delete(row)
            return True

        return self.db.run_tx(
            _impl, keys=(_ui_key(cid, mid),), retries=4
        )

    def mark_ui_message_attempt(
        self, chat_id: int, message_id: int, error: str
    ) -> Optional[int]:
        """Increment failure attempts; drop record after 3 attempts.

        Returns the new attempts count while the record is kept, or None when
        the record was removed/absent.
        """
        cid = int(chat_id)
        mid = int(message_id)
        text = str(error or "")[:2000]

        def _impl(s: Session) -> Optional[int]:
            row = s.scalar(
                select(GuestPaymentUiMessage).where(
                    GuestPaymentUiMessage.chat_id == cid,
                    GuestPaymentUiMessage.message_id == mid,
                )
            )
            if row is None:
                return None
            attempts = int(row.attempts or 0) + 1
            row.last_error = text
            if attempts >= MAX_UI_DELETE_ATTEMPTS:
                s.delete(row)
                return None
            row.attempts = attempts
            return attempts

        return self.db.run_tx(
            _impl, keys=(_ui_key(cid, mid),), retries=4
        )

    def list_ui_messages(
        self, admin_id: Optional[int] = None
    ) -> list[GuestPaymentUiMessage]:
        with self.db.session() as s:
            stmt = select(GuestPaymentUiMessage).order_by(
                GuestPaymentUiMessage.id
            )
            if admin_id is not None:
                stmt = stmt.where(
                    GuestPaymentUiMessage.admin_id == int(admin_id)
                )
            return list(s.scalars(stmt))

    def clear_ui_messages(self, admin_id: int) -> int:
        aid = int(admin_id)

        def _impl(s: Session) -> int:
            rows = list(
                s.scalars(
                    select(GuestPaymentUiMessage).where(
                        GuestPaymentUiMessage.admin_id == aid
                    )
                )
            )
            for row in rows:
                s.delete(row)
            return len(rows)

        return self.db.run_tx(_impl, retries=4)
