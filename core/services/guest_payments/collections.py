from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from core.db import Db
from core.errors import ServiceError
from core.models import (
    CollectionParticipant,
    GuestPayment,
    PaymentCollection,
    User,
)
from core.services.common import normalize_username, utcnow
from core.services.guest_payments.fee import (
    FeeConfig,
    FeeConfigError,
    fee_error_detail,
    format_decimal_plain,
    parse_fee_config,
)

_UNSET = object()
_TITLE_MAX_LEN = 128


def collection_key(collection_id: int) -> str:
    return f"guest_payment:collection:{int(collection_id)}"


def collection_user_key(collection_id: int, user_id: int) -> str:
    return f"guest_payment:collection:{int(collection_id)}:user:{int(user_id)}"


@dataclass(frozen=True)
class CollectionStats:
    collection: PaymentCollection
    participants_count: int
    paid_count: int
    unpaid_count: int
    total_minor: int
    payments_count: int = 0


@dataclass(frozen=True)
class CollectionParticipantView:
    user: User
    paid: bool


@dataclass(frozen=True)
class UserCollectionState:
    collection: PaymentCollection
    participates: bool


class CollectionService:
    def __init__(self, db: Db):
        self.db = db

    # ------------------------------------------------------------------
    # Collections
    # ------------------------------------------------------------------
    def get_collection(
        self, collection_id: int
    ) -> Optional[PaymentCollection]:
        with self.db.session() as s:
            return s.get(PaymentCollection, int(collection_id))

    @staticmethod
    def _require_collection(
        s: Session, collection_id: int
    ) -> PaymentCollection:
        row = s.get(PaymentCollection, int(collection_id))
        if row is None:
            raise ServiceError(404, "Сбор не найден")
        return row

    @staticmethod
    def _fee_from_collection(collection: PaymentCollection) -> FeeConfig:
        try:
            return FeeConfig.from_minor(
                int(collection.fee_amount_minor),
                collection.currency,
                collection.tolerance_percent,
            )
        except FeeConfigError as exc:
            raise ServiceError(
                422,
                "Сбор настроен некорректно: "
                f"{fee_error_detail(exc)}",
            ) from exc

    def get_fee_config(self, collection_id: int) -> FeeConfig:
        with self.db.session() as s:
            collection = self._require_collection(s, collection_id)
            return self._fee_from_collection(collection)

    def fee_config_for(self, collection: PaymentCollection) -> FeeConfig:
        return self._fee_from_collection(collection)

    @staticmethod
    def _clean_title(raw: Any) -> str:
        if raw is None:
            raise ServiceError(422, "Укажите название сбора")
        title = str(raw).strip()
        if not title:
            raise ServiceError(422, "Укажите название сбора")
        if len(title) > _TITLE_MAX_LEN:
            raise ServiceError(
                422,
                f"Название сбора не должно превышать "
                f"{_TITLE_MAX_LEN} символов",
            )
        return title

    @staticmethod
    def _parse_fee_inputs(
        amount_raw: Any, currency_raw: Any, tolerance_raw: Any
    ) -> FeeConfig:
        if amount_raw is None or not str(amount_raw).strip():
            raise ServiceError(422, "Укажите сумму взноса")
        if currency_raw is None or not str(currency_raw).strip():
            raise ServiceError(422, "Укажите код валюты")
        if tolerance_raw is None or not str(tolerance_raw).strip():
            raise ServiceError(422, "Укажите допустимое отклонение")
        try:
            return parse_fee_config(
                str(amount_raw),
                str(currency_raw),
                str(tolerance_raw),
            )
        except FeeConfigError as exc:
            raise ServiceError(422, fee_error_detail(exc)) from exc

    def create_collection(
        self,
        *,
        title: str,
        fee_amount: str,
        currency: str,
        tolerance_percent: str,
        reminders_enabled: bool = False,
        created_by: Optional[int] = None,
    ) -> PaymentCollection:
        clean_title = self._clean_title(title)
        fee = self._parse_fee_inputs(
            fee_amount, currency, tolerance_percent
        )
        now = utcnow()

        def _impl(s: Session) -> PaymentCollection:
            row = PaymentCollection(
                title=clean_title,
                fee_amount_minor=fee.amount_minor,
                currency=fee.currency_code,
                tolerance_percent=fee.tolerance_percent,
                reminders_enabled=bool(reminders_enabled),
                created_by=(
                    int(created_by) if created_by is not None else None
                ),
                created_at=now,
                updated_at=now,
            )
            s.add(row)
            s.flush()
            return row

        return self.db.run_tx(_impl, retries=4)

    def update_collection(
        self,
        collection_id: int,
        *,
        title: Any = _UNSET,
        fee_amount: Any = _UNSET,
        tolerance_percent: Any = _UNSET,
        reminders_enabled: Any = _UNSET,
        currency: Any = _UNSET,
    ) -> PaymentCollection:
        cid = int(collection_id)

        def _impl(s: Session) -> PaymentCollection:
            collection = self._require_collection(s, cid)
            if currency is not _UNSET:
                if currency is None or not str(currency).strip():
                    raise ServiceError(422, "Укажите код валюты")
                normalized = str(currency).strip().upper()
                if normalized != collection.currency:
                    raise ServiceError(
                        422, "Валюту сбора нельзя изменить"
                    )
            if title is not _UNSET:
                collection.title = self._clean_title(title)
            if fee_amount is not _UNSET or tolerance_percent is not _UNSET:
                existing_fee = self._fee_from_collection(collection)
                amount_raw = (
                    format_decimal_plain(existing_fee.amount)
                    if fee_amount is _UNSET
                    else fee_amount
                )
                tolerance_raw = (
                    format_decimal_plain(existing_fee.tolerance_percent)
                    if tolerance_percent is _UNSET
                    else tolerance_percent
                )
                fee = self._parse_fee_inputs(
                    amount_raw, collection.currency, tolerance_raw
                )
                collection.fee_amount_minor = fee.amount_minor
                collection.tolerance_percent = fee.tolerance_percent
            if reminders_enabled is not _UNSET:
                if reminders_enabled is None:
                    raise ServiceError(
                        422, "Некорректное значение напоминаний"
                    )
                collection.reminders_enabled = bool(reminders_enabled)
            collection.updated_at = utcnow()
            s.flush()
            return collection

        return self.db.run_tx(
            _impl, keys=(collection_key(cid),), retries=4
        )

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------
    @staticmethod
    def _paid_ids_in_collection(
        s: Session, collection_id: int
    ) -> set[int]:
        rows = s.execute(
            select(GuestPayment.user_id, GuestPayment.second_user_id).where(
                GuestPayment.collection_id == int(collection_id),
                GuestPayment.cancelled_at.is_(None),
            )
        )
        paid: set[int] = set()
        for uid, second in rows:
            paid.add(int(uid))
            if second is not None:
                paid.add(int(second))
        return paid

    def list_collections(self) -> list[CollectionStats]:
        with self.db.session() as s:
            collections = list(
                s.scalars(
                    select(PaymentCollection).order_by(PaymentCollection.id)
                )
            )
            if not collections:
                return []
            ids = [int(item.id) for item in collections]
            participants: dict[int, set[int]] = {cid: set() for cid in ids}
            participant_rows = s.execute(
                select(
                    CollectionParticipant.collection_id,
                    CollectionParticipant.user_id,
                ).where(CollectionParticipant.collection_id.in_(ids))
            )
            for cid, uid in participant_rows:
                participants[int(cid)].add(int(uid))
            paid: dict[int, set[int]] = {cid: set() for cid in ids}
            totals: dict[int, int] = {cid: 0 for cid in ids}
            counts: dict[int, int] = {cid: 0 for cid in ids}
            payment_rows = s.execute(
                select(
                    GuestPayment.collection_id,
                    GuestPayment.user_id,
                    GuestPayment.second_user_id,
                    GuestPayment.amount_minor,
                ).where(
                    GuestPayment.collection_id.in_(ids),
                    GuestPayment.cancelled_at.is_(None),
                )
            )
            for cid, uid, second, amount in payment_rows:
                key = int(cid)
                paid[key].add(int(uid))
                if second is not None:
                    paid[key].add(int(second))
                totals[key] += int(amount)
                counts[key] += 1
            result: list[CollectionStats] = []
            for item in collections:
                cid = int(item.id)
                participant_ids = participants[cid]
                paid_ids = paid[cid]
                result.append(
                    CollectionStats(
                        collection=item,
                        participants_count=len(participant_ids),
                        paid_count=len(paid_ids),
                        unpaid_count=len(participant_ids - paid_ids),
                        total_minor=totals[cid],
                        payments_count=counts[cid],
                    )
                )
            return result

    def collection_stats(self, collection_id: int) -> CollectionStats:
        cid = int(collection_id)
        with self.db.session() as s:
            collection = self._require_collection(s, cid)
            participant_ids = {
                int(uid)
                for uid in s.scalars(
                    select(CollectionParticipant.user_id).where(
                        CollectionParticipant.collection_id == cid
                    )
                )
            }
            rows = s.execute(
                select(
                    GuestPayment.user_id,
                    GuestPayment.second_user_id,
                    GuestPayment.amount_minor,
                ).where(
                    GuestPayment.collection_id == cid,
                    GuestPayment.cancelled_at.is_(None),
                )
            )
            paid: set[int] = set()
            total_minor = 0
            payments_count = 0
            for uid, second, amount in rows:
                paid.add(int(uid))
                if second is not None:
                    paid.add(int(second))
                total_minor += int(amount)
                payments_count += 1
            return CollectionStats(
                collection=collection,
                participants_count=len(participant_ids),
                paid_count=len(paid),
                unpaid_count=len(participant_ids - paid),
                total_minor=total_minor,
                payments_count=payments_count,
            )

    def list_reminder_collections(self) -> list[PaymentCollection]:
        with self.db.session() as s:
            stmt = (
                select(PaymentCollection)
                .where(PaymentCollection.reminders_enabled.is_(True))
                .order_by(PaymentCollection.id)
            )
            return list(s.scalars(stmt))

    # ------------------------------------------------------------------
    # Participants
    # ------------------------------------------------------------------
    def is_participant(self, collection_id: int, user_id: int) -> bool:
        with self.db.session() as s:
            return (
                s.get(
                    CollectionParticipant,
                    (int(collection_id), int(user_id)),
                )
                is not None
            )

    def list_participant_ids(self, collection_id: int) -> list[int]:
        with self.db.session() as s:
            rows = s.scalars(
                select(CollectionParticipant.user_id)
                .where(
                    CollectionParticipant.collection_id
                    == int(collection_id)
                )
                .order_by(CollectionParticipant.user_id)
            )
            return [int(uid) for uid in rows]

    def list_participants(self, collection_id: int) -> list[User]:
        with self.db.session() as s:
            stmt = (
                select(User)
                .join(
                    CollectionParticipant,
                    CollectionParticipant.user_id == User.id,
                )
                .where(
                    CollectionParticipant.collection_id
                    == int(collection_id)
                )
                .order_by(User.id)
            )
            return list(s.scalars(stmt))

    def add_participant(self, collection_id: int, user_id: int) -> bool:
        cid = int(collection_id)
        uid = int(user_id)

        def _impl(s: Session) -> bool:
            self._require_collection(s, cid)
            if s.get(User, uid) is None:
                raise ServiceError(404, "Пользователь не найден")
            existing = s.get(CollectionParticipant, (cid, uid))
            if existing is not None:
                return False
            s.add(
                CollectionParticipant(
                    collection_id=cid,
                    user_id=uid,
                    created_at=utcnow(),
                )
            )
            s.flush()
            return True

        return self.db.run_tx(
            _impl,
            keys=(collection_user_key(cid, uid),),
            retries=4,
        )

    def remove_participant(
        self, collection_id: int, user_id: int
    ) -> bool:
        cid = int(collection_id)
        uid = int(user_id)

        def _impl(s: Session) -> bool:
            self._require_collection(s, cid)
            active_id = s.scalar(
                select(GuestPayment.id)
                .where(
                    GuestPayment.collection_id == cid,
                    GuestPayment.cancelled_at.is_(None),
                    or_(
                        GuestPayment.user_id == uid,
                        GuestPayment.second_user_id == uid,
                    ),
                )
                .limit(1)
            )
            if active_id is not None:
                raise ServiceError(409, "Участник уже оплатил сбор")
            row = s.get(CollectionParticipant, (cid, uid))
            if row is None:
                return False
            s.delete(row)
            s.flush()
            return True

        return self.db.run_tx(
            _impl,
            keys=(collection_user_key(cid, uid),),
            retries=4,
        )

    def set_participation(
        self, user_id: int, collection_id: int, participates: bool
    ) -> bool:
        if participates:
            self.add_participant(collection_id, user_id)
            return True
        self.remove_participant(collection_id, user_id)
        return False

    def copy_participants(
        self, target_collection_id: int, source_collection_id: int
    ) -> int:
        target = int(target_collection_id)
        source = int(source_collection_id)
        if target == source:
            raise ServiceError(
                422, "Нельзя копировать участников из того же сбора"
            )
        with self.db.session() as s:
            self._require_collection(s, target)
            self._require_collection(s, source)
            source_ids = [
                int(uid)
                for uid in s.scalars(
                    select(CollectionParticipant.user_id)
                    .join(User, User.id == CollectionParticipant.user_id)
                    .where(
                        CollectionParticipant.collection_id == source
                    )
                    .order_by(CollectionParticipant.user_id)
                )
            ]
        keys = tuple(
            collection_user_key(target, uid) for uid in source_ids
        )

        def _impl(s: Session) -> int:
            self._require_collection(s, target)
            self._require_collection(s, source)
            if not source_ids:
                return 0
            existing = {
                int(uid)
                for uid in s.scalars(
                    select(CollectionParticipant.user_id).where(
                        CollectionParticipant.collection_id == target,
                        CollectionParticipant.user_id.in_(source_ids),
                    )
                )
            }
            now = utcnow()
            added = 0
            for uid in source_ids:
                if uid in existing:
                    continue
                s.add(
                    CollectionParticipant(
                        collection_id=target,
                        user_id=uid,
                        created_at=now,
                    )
                )
                added += 1
            s.flush()
            return added

        return self.db.run_tx(_impl, keys=keys, retries=4)

    def list_for_user(
        self, user_id: int
    ) -> list[UserCollectionState]:
        uid = int(user_id)
        with self.db.session() as s:
            if s.get(User, uid) is None:
                raise ServiceError(404, "Пользователь не найден")
            collections = list(
                s.scalars(
                    select(PaymentCollection).order_by(PaymentCollection.id)
                )
            )
            member_of = {
                int(cid)
                for cid in s.scalars(
                    select(CollectionParticipant.collection_id).where(
                        CollectionParticipant.user_id == uid
                    )
                )
            }
            return [
                UserCollectionState(
                    collection=item,
                    participates=int(item.id) in member_of,
                )
                for item in collections
            ]

    def search_participants(
        self,
        collection_id: int,
        *,
        query: str = "",
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[CollectionParticipantView], int]:
        cid = int(collection_id)
        limit_value = max(1, min(int(limit), 200))
        offset_value = max(0, int(offset))
        text = (query or "").strip()
        with self.db.session() as s:
            self._require_collection(s, cid)
            stmt = (
                select(User)
                .join(
                    CollectionParticipant,
                    CollectionParticipant.user_id == User.id,
                )
                .where(CollectionParticipant.collection_id == cid)
            )
            count_stmt = (
                select(func.count())
                .select_from(User)
                .join(
                    CollectionParticipant,
                    CollectionParticipant.user_id == User.id,
                )
                .where(CollectionParticipant.collection_id == cid)
            )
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

            dialect = s.get_bind().dialect.name
            if text and dialect == "sqlite":
                rows = list(s.scalars(stmt.order_by(User.id)))

                def _matches(user: User) -> bool:
                    if id_value is not None and int(user.id) == id_value:
                        return True
                    fields = (
                        user.username or "",
                        user.first_name or "",
                        user.last_name or "",
                        f"{user.first_name or ''} {user.last_name or ''}",
                    )
                    folded = [field.casefold() for field in fields]
                    return any(
                        needle in field
                        for needle in needles
                        for field in folded
                    )

                matched = [user for user in rows if _matches(user)]
                page = matched[
                    offset_value : offset_value + limit_value
                ]
                total = len(matched)
            else:
                if text:
                    or_parts = []
                    full_name = func.lower(
                        func.coalesce(User.first_name, "")
                        + " "
                        + func.coalesce(User.last_name, "")
                    )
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
                    condition = or_(*or_parts)
                    stmt = stmt.where(condition)
                    count_stmt = count_stmt.where(condition)
                total = int(s.scalar(count_stmt) or 0)
                page = list(
                    s.scalars(
                        stmt.order_by(User.id)
                        .limit(limit_value)
                        .offset(offset_value)
                    )
                )
            paid_ids = self._paid_ids_in_collection(s, cid)
            return (
                [
                    CollectionParticipantView(
                        user=user, paid=int(user.id) in paid_ids
                    )
                    for user in page
                ],
                total,
            )

    def user_participating_ids(self, user_id: int) -> Iterable[int]:
        with self.db.session() as s:
            return [
                int(cid)
                for cid in s.scalars(
                    select(CollectionParticipant.collection_id).where(
                        CollectionParticipant.user_id == int(user_id)
                    )
                )
            ]
