from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile

from api.deps import ServicesDep
from api.miniapp_api.common import (
    candidate_out,
    finance_settings_out,
    finance_summary,
    payment_out,
    payment_view_out,
    require_admin,
    require_fee_config,
)
from api.schemas import (
    MiniAppCandidateLookupOut,
    MiniAppFinanceSettingsOut,
    MiniAppFinanceSettingsPatch,
    MiniAppFinanceSummaryOut,
    MiniAppLookupRequest,
    MiniAppManualPaymentRequest,
    MiniAppPaymentActionOut,
    MiniAppPaymentOut,
    MiniAppPaymentPage,
    MiniAppSecondUserAttachRequest,
    MiniAppStatementAnalysisOut,
    MiniAppStatementConfirmRequest,
    MiniAppStatementRowOut,
    MiniAppUnpaidPage,
    UserOut,
)
from core.context import Services
from core.services.guest_payments.fee import FeeConfig, FeeConfigError
from core.services.guest_payments.statement import (
    MAX_PDF_BYTES,
    has_pdf_magic,
    validate_pdf_metadata,
)
from core.services.guest_payments.workflow import (
    CandidateLookup,
    PaidPaymentView,
)

logger = logging.getLogger("api.miniapp")
router = APIRouter(prefix="/finance")


def _lookup_out(lookup: CandidateLookup) -> MiniAppCandidateLookupOut:
    return MiniAppCandidateLookupOut(
        status=lookup.status,
        candidate=candidate_out(lookup.candidate),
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
    if (
        view is None
        or view.payment.cancelled_at is not None
    ):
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


@router.get("", response_model=MiniAppFinanceSummaryOut)
def get_finance_summary(
    request: Request, services: ServicesDep
) -> MiniAppFinanceSummaryOut:
    require_admin(request)
    return finance_summary(services)


def _finance_settings_error(exc: FeeConfigError) -> HTTPException:
    text = str(exc)
    if "TOLERANCE" in text:
        detail = "Отклонение должно быть числом от 0 до 49,99%."
    elif "CURRENCY" in text:
        detail = "Валюта взноса настроена неверно."
    elif (
        "AMOUNT" in text
        or "Amount" in text
        or "decimal" in text.lower()
        or "separator" in text.lower()
        or "digits" in text.lower()
    ):
        detail = "Сумма взноса должна быть положительным числом."
    else:
        detail = "Проверьте сумму взноса и отклонение."
    return HTTPException(status_code=422, detail=detail)


@router.get("/settings", response_model=MiniAppFinanceSettingsOut)
def get_finance_settings(
    request: Request, services: ServicesDep
) -> MiniAppFinanceSettingsOut:
    require_admin(request)
    return finance_settings_out(services)


@router.put("/settings", response_model=MiniAppFinanceSettingsOut)
def update_finance_settings(
    payload: MiniAppFinanceSettingsPatch,
    request: Request,
    services: ServicesDep,
) -> MiniAppFinanceSettingsOut:
    actor = require_admin(request)
    try:
        fee = services.settings.set_guest_fee_settings(
            payload.fee_amount, payload.tolerance_percent
        )
    except FeeConfigError as exc:
        raise _finance_settings_error(exc) from exc
    logger.info(
        "MiniApp finance settings updated actor_id=%s fee_amount_minor=%s currency=%s tolerance=%s",
        actor.id,
        fee.amount_minor,
        fee.currency_code,
        fee.tolerance_percent,
    )
    return finance_settings_out(services)


@router.post(
    "/manual/lookup", response_model=MiniAppCandidateLookupOut
)
def manual_lookup(
    payload: MiniAppLookupRequest,
    request: Request,
    services: ServicesDep,
) -> MiniAppCandidateLookupOut:
    require_admin(request)
    require_fee_config(services)
    lookup = services.guest_payments_workflow.find_candidate(
        payload.query
    )
    return _lookup_out(lookup)


@router.post("/manual/payments", response_model=MiniAppPaymentActionOut)
def manual_payment(
    payload: MiniAppManualPaymentRequest,
    request: Request,
    services: ServicesDep,
) -> MiniAppPaymentActionOut:
    actor = require_admin(request)
    fee = require_fee_config(services)
    lookup = services.guest_payments_workflow.find_candidate(payload.query)
    if lookup.status == "not_found" or lookup.candidate is None:
        raise HTTPException(
            status_code=404,
            detail="Пользователь не найден. Измените запрос и повторите поиск.",
        )
    if lookup.candidate.user_id != payload.user_id:
        raise HTTPException(
            status_code=409,
            detail="Результат поиска изменился. Повторите поиск.",
        )
    if lookup.status == "already_paid":
        existing = services.guest_payments.get_active_for_user(
            lookup.candidate.user_id
        )
        return _action_out(
            services,
            "already_paid",
            int(existing.id) if existing is not None else None,
        )
    result = services.guest_payments_workflow.confirm_manual_payment(
        payload.query,
        lookup.candidate,
        fee,
        actor_id=int(actor.id),
    )
    logger.info(
        "MiniApp manual payment actor_id=%s user_id=%s status=%s",
        actor.id,
        lookup.candidate.user_id,
        result.status,
    )
    return _action_out(
        services,
        result.status,
        int(result.payment.id) if result.payment is not None else None,
    )


@router.post(
    "/statements/analyze", response_model=MiniAppStatementAnalysisOut
)
async def analyze_statement(
    request: Request,
    services: ServicesDep,
    file: UploadFile = File(...),
) -> MiniAppStatementAnalysisOut:
    require_admin(request)
    fee = require_fee_config(services)
    metadata_error = validate_pdf_metadata(
        file.filename, file.content_type, file.size
    )
    if metadata_error:
        raise HTTPException(status_code=422, detail=metadata_error)
    data = await file.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(
            status_code=413, detail="Файл слишком большой (максимум 20 МиБ)."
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
            data,
            fee,
        )
    except Exception as exc:
        logger.warning(
            "MiniApp PDF analysis failed: %s", exc, exc_info=True
        )
        raise HTTPException(
            status_code=422,
            detail="Не удалось прочитать PDF. Убедитесь, что это PDF-выписка.",
        ) from exc
    return MiniAppStatementAnalysisOut(
        rows=_statement_rows(session, fee),
        errors=list(session.errors),
    )


@router.post(
    "/statements/confirm", response_model=MiniAppPaymentActionOut
)
def confirm_statement_row(
    payload: MiniAppStatementConfirmRequest,
    request: Request,
    services: ServicesDep,
) -> MiniAppPaymentActionOut:
    actor = require_admin(request)
    fee = require_fee_config(services)
    result = (
        services.guest_payments_workflow.confirm_statement_charge(
            user_id=payload.user_id,
            amount_minor=payload.amount_minor,
            currency=payload.currency,
            guests_covered=payload.guests_covered,
            details=payload.details,
            fee=fee,
            actor_id=int(actor.id),
        )
    )
    logger.info(
        "MiniApp statement payment actor_id=%s user_id=%s guests=%s status=%s",
        actor.id,
        payload.user_id,
        payload.guests_covered,
        result.status,
    )
    return _action_out(
        services,
        result.status,
        int(result.payment.id) if result.payment is not None else None,
    )


@router.get("/payments", response_model=MiniAppPaymentPage)
def list_payments(
    request: Request,
    services: ServicesDep,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> MiniAppPaymentPage:
    require_admin(request)
    page = services.guest_payments_workflow.list_paid_page(
        limit=limit, offset=offset
    )
    return MiniAppPaymentPage(
        items=[_view_out(view) for view in page.items],
        total=page.total,
    )


@router.get("/payments/{payment_id}", response_model=MiniAppPaymentOut)
def get_payment(
    payment_id: int, request: Request, services: ServicesDep
) -> MiniAppPaymentOut:
    require_admin(request)
    view = _active_view_or_404(services, payment_id)
    return _view_out(view)


@router.post(
    "/payments/{payment_id}/cancel", response_model=MiniAppPaymentOut
)
def cancel_payment(
    payment_id: int, request: Request, services: ServicesDep
) -> MiniAppPaymentOut:
    actor = require_admin(request)
    _active_view_or_404(services, payment_id)
    payment = services.guest_payments.cancel_payment(
        payment_id, int(actor.id)
    )
    if payment is None:
        raise HTTPException(status_code=404, detail="Оплата не найдена")
    logger.info(
        "MiniApp payment cancelled actor_id=%s payment_id=%s",
        actor.id,
        payment_id,
    )
    view = services.guest_payments_workflow.get_paid_payment(payment_id)
    if view is None:
        raise HTTPException(status_code=404, detail="Оплата не найдена")
    return _view_out(view)


@router.post(
    "/payments/{payment_id}/second-user/lookup",
    response_model=MiniAppCandidateLookupOut,
)
def lookup_second_user(
    payment_id: int,
    payload: MiniAppLookupRequest,
    request: Request,
    services: ServicesDep,
) -> MiniAppCandidateLookupOut:
    require_admin(request)
    view = _active_view_or_404(services, payment_id)
    _require_second_slot(view)
    lookup = services.guest_payments_workflow.find_second_candidate(
        payload.query, int(view.payment.user_id)
    )
    return _lookup_out(lookup)


@router.post(
    "/payments/{payment_id}/second-user",
    response_model=MiniAppPaymentOut,
)
def attach_second_user(
    payment_id: int,
    payload: MiniAppSecondUserAttachRequest,
    request: Request,
    services: ServicesDep,
) -> MiniAppPaymentOut:
    actor = require_admin(request)
    _active_view_or_404(services, payment_id)
    result = services.guest_payments.attach_second_user(
        payment_id, payload.user_id
    )
    messages = {
        "not_found": (404, "Оплата или пользователь не найдены"),
        "cancelled": (409, "Оплата отменена"),
        "same_as_first": (409, "Нельзя указать первого участника"),
        "not_group": (409, "Эта оплата не рассчитана на двоих"),
        "conflict": (409, "Второй участник уже указан"),
        "already_paid": (409, "Этот пользователь уже оплатил"),
    }
    if not result.ok:
        code, detail = messages.get(
            result.status, (409, "Не удалось указать второго участника")
        )
        raise HTTPException(status_code=code, detail=detail)
    logger.info(
        "MiniApp second user updated actor_id=%s payment_id=%s user_id=%s status=%s",
        actor.id,
        payment_id,
        payload.user_id,
        result.status,
    )
    view = _active_view_or_404(services, payment_id)
    return _view_out(view)


@router.get("/unpaid", response_model=MiniAppUnpaidPage)
def list_unpaid(
    request: Request,
    services: ServicesDep,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> MiniAppUnpaidPage:
    require_admin(request)
    total = services.guest_payments.count_unpaid_users()
    users = services.guest_payments.list_unpaid_users(
        limit=limit, offset=offset
    )
    return MiniAppUnpaidPage(
        items=[UserOut.model_validate(user) for user in users],
        total=total,
    )


@router.post(
    "/unpaid/{user_id}/pay", response_model=MiniAppPaymentActionOut
)
def pay_unpaid_user(
    user_id: int,
    request: Request,
    services: ServicesDep,
) -> MiniAppPaymentActionOut:
    actor = require_admin(request)
    fee = require_fee_config(services)
    user = services.users.get(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if user.is_admin:
        raise HTTPException(
            status_code=409,
            detail="Администратор не входит в список оплат",
        )
    name = " ".join(
        part
        for part in (
            (user.first_name or "").strip(),
            (user.last_name or "").strip(),
        )
        if part
    )
    tag = f"@{user.username}" if user.username else ""
    details = " ".join(part for part in (name, tag) if part).strip()
    result = services.guest_payments_workflow.confirm_manual_user_payment(
        user_id=int(user.id),
        fee=fee,
        actor_id=int(actor.id),
        payer_details=details or f"ID {user.id}",
    )
    logger.info(
        "MiniApp unpaid user payment actor_id=%s user_id=%s status=%s",
        actor.id,
        user.id,
        result.status,
    )
    return _action_out(
        services,
        result.status,
        int(result.payment.id) if result.payment is not None else None,
    )
