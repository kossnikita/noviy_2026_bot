from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable, Iterable, Optional

from moneyed import Money

from core.errors import ServiceError
from core.models import GuestPayment, User
from core.services.guest_payments.fee import FeeConfig
from core.services.guest_payments.matching import match_candidate
from core.services.guest_payments.service import (
    GuestPaymentRecordResult,
    GuestPaymentService,
)
from core.services.guest_payments.statement import (
    ParsedStatement,
    StatementEntry,
    parse_statement_pdf,
)
from core.services.users import UserService


@dataclass(frozen=True)
class Candidate:
    user_id: int
    username: Optional[str]
    first_name: Optional[str]
    last_name: Optional[str]
    is_blacklisted: bool = False

    @classmethod
    def from_user(cls, user: Any) -> "Candidate":
        return cls(
            user_id=int(getattr(user, "id")),
            username=getattr(user, "username", None),
            first_name=getattr(user, "first_name", None),
            last_name=getattr(user, "last_name", None),
            is_blacklisted=bool(
                getattr(user, "is_blacklisted", False)
            ),
        )


@dataclass
class PendingRow:
    row_index: int
    entry: StatementEntry
    candidate: Candidate
    guests_covered: int
    amount_minor: int


@dataclass
class RowOutcome:
    row_index: int
    status: str
    reason: Optional[str] = None
    candidate: Optional[Candidate] = None
    second_candidate: Optional[Candidate] = None
    amount: Optional[Money] = None
    guests_covered: int = 1
    payment_id: Optional[int] = None
    second_anonymous: bool = False
    details: str = ""
    date: str = ""


@dataclass
class StatementSession:
    token: str = ""
    rows: list[PendingRow] = field(default_factory=list)
    outcomes: list[RowOutcome] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    next_index: int = 0
    current_row_index: Optional[int] = None
    current_row: Optional[PendingRow] = None
    current_payment_id: Optional[int] = None


@dataclass(frozen=True)
class CandidateLookup:
    status: str
    candidate: Optional[Candidate] = None


@dataclass(frozen=True)
class PaidPaymentView:
    payment: GuestPayment
    first_user: Optional[User]
    second_user: Optional[User]


@dataclass(frozen=True)
class PaidPaymentsPage:
    items: list[PaidPaymentView]
    total: int


class GuestPaymentsWorkflowService:
    def __init__(
        self,
        payments: GuestPaymentService,
        users: UserService,
    ):
        self.payments = payments
        self.users = users

    def _load_all_users(self) -> list[Any]:
        users: list[Any] = []
        offset = 0
        page_size = 1000
        while True:
            chunk = self.users.list_users(page_size, offset)
            users.extend(chunk)
            if len(chunk) < page_size:
                break
            offset += len(chunk)
        return users

    def review_statement(
        self, parsed: ParsedStatement, fee: FeeConfig
    ) -> StatementSession:
        users = self._load_all_users()

        def _outcome(
            entry: StatementEntry,
            status: str,
            *,
            reason: Optional[str] = None,
            candidate: Optional[Candidate] = None,
            guests_covered: int = 1,
        ) -> RowOutcome:
            return RowOutcome(
                row_index=entry.row_index,
                status=status,
                reason=reason,
                candidate=candidate,
                amount=entry.amount,
                guests_covered=guests_covered,
                details=entry.details_raw,
                date=entry.date,
            )

        stmt = StatementSession(errors=list(parsed.errors))
        for entry in parsed.rows:
            if entry.blocked:
                stmt.outcomes.append(
                    _outcome(
                        entry,
                        "blocked",
                        reason=entry.blocked_reason
                        or "сумма заблокирована / ожидает подтверждения",
                    )
                )
                continue
            if entry.amount.currency.code != fee.currency_code:
                stmt.outcomes.append(
                    _outcome(
                        entry, "wrong_currency", reason="валюта не подходит"
                    )
                )
                continue
            guests_covered = fee.match_guests_covered(entry.amount.amount)
            if guests_covered is None:
                stmt.outcomes.append(
                    _outcome(
                        entry, "wrong_amount", reason="сумма не подходит"
                    )
                )
                continue
            amount_minor = fee.to_minor(entry.amount.amount)
            if amount_minor is None:
                stmt.outcomes.append(
                    _outcome(
                        entry, "wrong_amount", reason="сумма не подходит"
                    )
                )
                continue
            hint = entry.details_clean
            if not hint:
                stmt.outcomes.append(
                    _outcome(
                        entry, "name_not_found", reason="имя не найдено"
                    )
                )
                continue
            user = match_candidate(hint, users)
            if user is None:
                stmt.outcomes.append(
                    _outcome(
                        entry, "name_not_found", reason="имя не найдено"
                    )
                )
                continue
            candidate = Candidate.from_user(user)
            if self.payments.has_paid(candidate.user_id):
                stmt.outcomes.append(
                    _outcome(
                        entry,
                        "already_paid",
                        reason="уже оплатил",
                        candidate=candidate,
                        guests_covered=guests_covered,
                    )
                )
                continue
            stmt.rows.append(
                PendingRow(
                    row_index=entry.row_index,
                    entry=entry,
                    candidate=candidate,
                    guests_covered=guests_covered,
                    amount_minor=amount_minor,
                )
            )
        return stmt

    def prepare_statement_pdf(
        self,
        data: bytes,
        fee: FeeConfig,
        *,
        parser: Callable[[bytes], ParsedStatement] = parse_statement_pdf,
    ) -> StatementSession:
        parsed = parser(data)
        return self.review_statement(parsed, fee)

    def find_candidate(
        self,
        query: str,
        *,
        exclude_ids: Iterable[int] = (),
    ) -> CandidateLookup:
        users = self._load_all_users()
        user = match_candidate(query, users, exclude_ids=exclude_ids)
        if user is None:
            return CandidateLookup("not_found")
        candidate = Candidate.from_user(user)
        if self.payments.has_paid(candidate.user_id):
            return CandidateLookup("already_paid", candidate)
        return CandidateLookup("ok", candidate)

    def find_second_candidate(
        self, query: str, first_user_id: int
    ) -> CandidateLookup:
        users = self._load_all_users()
        user = match_candidate(query, users)
        if user is None:
            return CandidateLookup("not_found")
        candidate = Candidate.from_user(user)
        if candidate.user_id == int(first_user_id):
            return CandidateLookup("same_as_first", candidate)
        if self.payments.has_paid(candidate.user_id):
            return CandidateLookup("already_paid", candidate)
        return CandidateLookup("ok", candidate)

    def confirm_statement_row(
        self,
        row: PendingRow,
        fee: FeeConfig,
        *,
        actor_id: int,
    ) -> GuestPaymentRecordResult:
        return self.payments.record_payment(
            user_id=row.candidate.user_id,
            amount_minor=row.amount_minor,
            currency=fee.currency_code,
            guests_covered=row.guests_covered,
            source="pdf",
            payer_details=row.entry.details_raw,
            created_by=actor_id,
        )

    def confirm_statement_charge(
        self,
        *,
        user_id: int,
        amount_minor: int,
        currency: str,
        guests_covered: int,
        details: Optional[str],
        fee: FeeConfig,
        actor_id: int,
    ) -> GuestPaymentRecordResult:
        cur = str(currency or "").strip().upper()
        if cur != fee.currency_code:
            raise ServiceError(
                422, "Валюта не совпадает с настроенным взносом"
            )
        amount_value = int(amount_minor)
        guests = int(guests_covered)
        if amount_value <= 0 or guests not in (1, 2):
            raise ServiceError(422, "Некорректная сумма или число гостей")
        major = Decimal(amount_value) / (Decimal(10) ** fee.exponent)
        if fee.to_minor(major) != amount_value:
            raise ServiceError(422, "Некорректная сумма взноса")
        matched = fee.match_guests_covered(major)
        if matched != guests:
            raise ServiceError(422, "Сумма не соответствует взносу")
        return self.payments.record_payment(
            user_id=int(user_id),
            amount_minor=amount_value,
            currency=fee.currency_code,
            guests_covered=guests,
            source="pdf",
            payer_details=(details or "").strip() or None,
            created_by=actor_id,
        )

    def confirm_manual_user_payment(
        self,
        *,
        user_id: int,
        fee: FeeConfig,
        actor_id: int,
        payer_details: Optional[str] = None,
    ) -> GuestPaymentRecordResult:
        return self.payments.record_payment(
            user_id=int(user_id),
            amount_minor=fee.amount_minor,
            currency=fee.currency_code,
            guests_covered=1,
            source="manual",
            payer_details=(payer_details or "").strip() or None,
            created_by=actor_id,
        )

    def confirm_manual_payment(
        self,
        query_text: str,
        candidate: Candidate,
        fee: FeeConfig,
        *,
        actor_id: int,
    ) -> GuestPaymentRecordResult:
        return self.confirm_manual_user_payment(
            user_id=candidate.user_id,
            fee=fee,
            actor_id=actor_id,
            payer_details=query_text,
        )

    def _paid_view(self, payment: GuestPayment) -> PaidPaymentView:
        first_user = self.users.get(int(payment.user_id))
        second_user = (
            self.users.get(int(payment.second_user_id))
            if payment.second_user_id is not None
            else None
        )
        return PaidPaymentView(
            payment=payment,
            first_user=first_user,
            second_user=second_user,
        )

    def get_paid_payment(self, payment_id: int) -> Optional[PaidPaymentView]:
        payment = self.payments.get_payment(payment_id)
        if payment is None:
            return None
        return self._paid_view(payment)

    def list_paid_page(
        self, *, limit: int = 10, offset: int = 0
    ) -> PaidPaymentsPage:
        total = self.payments.count_active_payments()
        payments = self.payments.list_active_payments(
            limit=limit, offset=offset
        )
        user_ids: set[int] = set()
        for payment in payments:
            user_ids.add(int(payment.user_id))
            if payment.second_user_id is not None:
                user_ids.add(int(payment.second_user_id))
        users: dict[int, Optional[User]] = {}
        for uid in user_ids:
            users[uid] = self.users.get(uid)
        items = [
            PaidPaymentView(
                payment=payment,
                first_user=users.get(int(payment.user_id)),
                second_user=(
                    users.get(int(payment.second_user_id))
                    if payment.second_user_id is not None
                    else None
                ),
            )
            for payment in payments
        ]
        return PaidPaymentsPage(items=items, total=total)


__all__ = [
    "Candidate",
    "CandidateLookup",
    "GuestPaymentsWorkflowService",
    "PaidPaymentView",
    "PaidPaymentsPage",
    "PendingRow",
    "RowOutcome",
    "StatementSession",
]
