from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import HTTPException, UploadFile

from api.schemas import (
    MiniAppCandidateLookupOut,
    MiniAppCandidateOut,
    MiniAppCollectionOut,
    MiniAppCollectionParticipantOut,
    MiniAppCollectionPatch,
    MiniAppFinanceOverviewOut,
    MiniAppPaymentActionOut,
    MiniAppPaymentOut,
    MiniAppStatementAnalysisOut,
    MiniAppStatementRowOut,
    UserOut,
)
from core.context import Services
from core.services import (
    AttachSecondUserResult,
    CollectionParticipantView,
    CollectionStats,
    GuestPaymentsWorkflowService,
)
from core.services.guest_payments.fee import FeeConfig, format_decimal_plain
from core.services.guest_payments.statement import (
    MAX_PDF_BYTES,
    has_pdf_magic,
    validate_pdf_metadata,
)
from core.services.guest_payments.workflow import (
    Candidate,
    CandidateLookup,
    PaidPaymentView,
)

logger = logging.getLogger("api.finance_common")


def require_collection_fee(
    services: Services, collection_id: int
) -> FeeConfig:
    return services.collections.get_fee_config(collection_id)


def collection_out(
    services: Services, stats: CollectionStats
) -> MiniAppCollectionOut:
    collection = stats.collection
    fee = services.collections.fee_config_for(collection)
    return MiniAppCollectionOut(
        id=int(collection.id),
        title=collection.title,
        fee_amount_minor=int(collection.fee_amount_minor),
        fee_amount=format_decimal_plain(fee.amount),
        currency=collection.currency,
        tolerance_percent=format_decimal_plain(fee.tolerance_percent),
        reminders_enabled=bool(collection.reminders_enabled),
        created_by=(
            int(collection.created_by)
            if collection.created_by is not None
            else None
        ),
        created_at=collection.created_at,
        updated_at=collection.updated_at,
        participants_count=stats.participants_count,
        paid_count=stats.paid_count,
        unpaid_count=stats.unpaid_count,
        total_minor=int(stats.total_minor),
        payments_count=stats.payments_count,
    )


def finance_overview(services: Services) -> MiniAppFinanceOverviewOut:
    stats_list = services.collections.list_collections()
    totals: dict[str, int] = {}
    unpaid_count = 0
    payments_count = 0
    for stats in stats_list:
        currency = stats.collection.currency
        totals[currency] = totals.get(currency, 0) + int(stats.total_minor)
        unpaid_count += int(stats.unpaid_count)
        payments_count += int(stats.payments_count)
    return MiniAppFinanceOverviewOut(
        available=bool(stats_list),
        collections_count=len(stats_list),
        unpaid_count=unpaid_count,
        payments_count=payments_count,
        totals_minor=totals,
    )


def candidate_out(candidate: Optional[Candidate]) -> Optional[MiniAppCandidateOut]:
    if candidate is None:
        return None
    return MiniAppCandidateOut(
        user_id=candidate.user_id,
        username=candidate.username,
        first_name=candidate.first_name,
        last_name=candidate.last_name,
        is_blacklisted=candidate.is_blacklisted,
    )


def payment_view_out(view: PaidPaymentView) -> MiniAppPaymentOut:
    payment = view.payment
    return MiniAppPaymentOut(
        id=int(payment.id),
        collection_id=int(payment.collection_id),
        user_id=int(payment.user_id),
        second_user_id=(
            int(payment.second_user_id)
            if payment.second_user_id is not None
            else None
        ),
        first_user=(
            UserOut.model_validate(view.first_user)
            if view.first_user is not None
            else None
        ),
        second_user=(
            UserOut.model_validate(view.second_user)
            if view.second_user is not None
            else None
        ),
        amount_minor=int(payment.amount_minor),
        currency=payment.currency,
        guests_covered=int(payment.guests_covered),
        source=payment.source,
        payer_details=payment.payer_details,
        created_by=(
            int(payment.created_by)
            if payment.created_by is not None
            else None
        ),
        created_at=payment.created_at,
        cancelled_at=payment.cancelled_at,
        cancelled_by=(
            int(payment.cancelled_by)
            if payment.cancelled_by is not None
            else None
        ),
    )


def payment_out(
    workflow: GuestPaymentsWorkflowService, payment_id: int
) -> Optional[MiniAppPaymentOut]:
    view = workflow.get_paid_payment(int(payment_id))
    if view is None:
        return None
    return payment_view_out(view)


def _lookup_out(lookup: CandidateLookup) -> MiniAppCandidateLookupOut:
    return MiniAppCandidateLookupOut(
        status=lookup.status,
        candidate=candidate_out(lookup.candidate),
        reason=lookup.reason,
    )


def _action_out(
    services: Services, status_value: str, payment_id: int | None
) -> MiniAppPaymentActionOut:
    payment = (
        payment_out(services.guest_payments_workflow, payment_id)
        if payment_id is not None
        else None
    )
    return MiniAppPaymentActionOut(status=status_value, payment=payment)


def _view_out(view: PaidPaymentView) -> MiniAppPaymentOut:
    return payment_view_out(view)


def _active_view_or_404(
    services: Services, payment_id: int
) -> PaidPaymentView:
    view = services.guest_payments_workflow.get_paid_payment(payment_id)
    if view is None or view.payment.cancelled_at is not None:
        raise HTTPException(status_code=404, detail="Оплата не найдена")
    return view


def _require_second_slot(view: PaidPaymentView) -> None:
    payment = view.payment
    if payment.cancelled_at is not None:
        raise HTTPException(status_code=409, detail="Оплата отменена")
    if int(payment.guests_covered) != 2:
        raise HTTPException(
            status_code=409, detail="Эта оплата не рассчитана на двоих"
        )
    if payment.second_user_id is not None:
        raise HTTPException(
            status_code=409, detail="Второй участник уже указан"
        )


def _require_collection_or_404(
    services: Services, collection_id: int
) -> None:
    if services.collections.get_collection(collection_id) is None:
        raise HTTPException(status_code=404, detail="Сбор не найден")


def _participant_out(
    view: CollectionParticipantView,
) -> MiniAppCollectionParticipantOut:
    user = UserOut.model_validate(view.user)
    return MiniAppCollectionParticipantOut(
        **user.model_dump(), paid=view.paid
    )


def _statement_rows(
    session, fee: FeeConfig
) -> list[MiniAppStatementRowOut]:
    rows: list[MiniAppStatementRowOut] = []
    for pending in session.rows:
        rows.append(
            MiniAppStatementRowOut(
                row_index=pending.row_index,
                date=pending.entry.date,
                status="pending",
                reason=None,
                candidate=candidate_out(pending.candidate),
                amount_minor=pending.amount_minor,
                currency=pending.entry.currency,
                guests_covered=pending.guests_covered,
                details=pending.entry.details_raw,
            )
        )
    for outcome in session.outcomes:
        amount_minor = (
            fee.to_minor(outcome.amount.amount)
            if outcome.amount is not None
            else None
        )
        currency = (
            outcome.amount.currency.code
            if outcome.amount is not None
            else None
        )
        rows.append(
            MiniAppStatementRowOut(
                row_index=outcome.row_index,
                date=outcome.date or None,
                status=outcome.status,
                reason=outcome.reason,
                candidate=candidate_out(outcome.candidate),
                amount_minor=amount_minor,
                currency=currency,
                guests_covered=outcome.guests_covered,
                details=outcome.details,
            )
        )
    rows.sort(key=lambda item: item.row_index)
    return rows


def validated_collection_updates(payload: MiniAppCollectionPatch) -> dict:
    fields = set(payload.model_fields_set)
    if not fields:
        raise HTTPException(
            status_code=422, detail="Нет изменений для сохранения"
        )
    if "title" in fields and payload.title is None:
        raise HTTPException(status_code=422, detail="Укажите название сбора")
    if "fee_amount" in fields and payload.fee_amount is None:
        raise HTTPException(status_code=422, detail="Укажите сумму взноса")
    if "tolerance_percent" in fields and payload.tolerance_percent is None:
        raise HTTPException(
            status_code=422, detail="Укажите допустимое отклонение"
        )
    if "reminders_enabled" in fields and payload.reminders_enabled is None:
        raise HTTPException(
            status_code=422, detail="Некорректное значение напоминаний"
        )
    updates: dict = {}
    for field in (
        "title",
        "fee_amount",
        "tolerance_percent",
        "reminders_enabled",
    ):
        if field in fields:
            updates[field] = getattr(payload, field)
    return updates


async def analyze_statement_pdf(
    services: Services,
    collection_id: int,
    fee: FeeConfig,
    file: UploadFile,
) -> MiniAppStatementAnalysisOut:
    metadata_error = validate_pdf_metadata(
        file.filename, file.content_type, file.size
    )
    if metadata_error:
        raise HTTPException(status_code=422, detail=metadata_error)
    data = await file.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        max_mib = MAX_PDF_BYTES // (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"Файл слишком большой (максимум {max_mib} МиБ).",
        )
    if not data:
        raise HTTPException(status_code=422, detail="Файл пустой.")
    if not has_pdf_magic(data):
        raise HTTPException(
            status_code=422, detail="Файл не является корректным PDF."
        )
    try:
        session = await asyncio.to_thread(
            services.guest_payments_workflow.prepare_statement_pdf,
            collection_id,
            data,
            fee,
        )
    except Exception as exc:
        logger.warning("PDF analysis failed: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=422,
            detail="Не удалось прочитать PDF. Убедитесь, что это PDF-выписка.",
        ) from exc
    return MiniAppStatementAnalysisOut(
        rows=_statement_rows(session, fee),
        errors=list(session.errors),
    )


def _raise_attach_error(result: AttachSecondUserResult) -> None:
    messages = {
        "not_found": (404, "Оплата или пользователь не найдены"),
        "cancelled": (409, "Оплата отменена"),
        "same_as_first": (409, "Нельзя указать первого участника"),
        "not_group": (409, "Эта оплата не рассчитана на двоих"),
        "not_participant": (409, "Пользователь не участвует в сборе"),
        "conflict": (409, "Второй участник уже указан"),
        "already_paid": (409, "Этот пользователь уже оплатил"),
    }
    if not result.ok:
        code, detail = messages.get(
            result.status, (409, "Не удалось указать второго участника")
        )
        raise HTTPException(status_code=code, detail=detail)
