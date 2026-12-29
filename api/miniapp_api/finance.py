from __future__ import annotations

import logging

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile

from api.deps import ServicesDep
from api.finance_common import (
    _action_out,
    _active_view_or_404,
    _lookup_out,
    _participant_out,
    _raise_attach_error,
    _require_collection_or_404,
    _require_second_slot,
    _view_out,
    analyze_statement_pdf,
    collection_out,
    require_collection_fee,
    validated_collection_updates,
)
from api.miniapp_api.common import require_admin
from api.schemas import (
    MiniAppCandidateLookupOut,
    MiniAppCollectionCopyOut,
    MiniAppCollectionCreate,
    MiniAppCollectionOut,
    MiniAppCollectionParticipantCreate,
    MiniAppCollectionParticipantPage,
    MiniAppCollectionPatch,
    MiniAppCollectionSummaryOut,
    MiniAppLookupRequest,
    MiniAppManualPaymentRequest,
    MiniAppPaymentActionOut,
    MiniAppPaymentOut,
    MiniAppPaymentPage,
    MiniAppSecondUserAttachRequest,
    MiniAppStatementAnalysisOut,
    MiniAppStatementConfirmRequest,
    MiniAppUnpaidPage,
    UserOut,
)
from core.services.guest_payments.fee import format_decimal_plain

logger = logging.getLogger("api.miniapp")
router = APIRouter(prefix="/finance")


# ----------------------------------------------------------------------
# Collections
# ----------------------------------------------------------------------
@router.get("/collections", response_model=list[MiniAppCollectionOut])
def list_collections(
    request: Request, services: ServicesDep
) -> list[MiniAppCollectionOut]:
    require_admin(request)
    return [
        collection_out(services, stats)
        for stats in services.collections.list_collections()
    ]


@router.post(
    "/collections",
    response_model=MiniAppCollectionOut,
    status_code=201,
)
def create_collection(
    payload: MiniAppCollectionCreate,
    request: Request,
    services: ServicesDep,
) -> MiniAppCollectionOut:
    actor = require_admin(request)
    collection = services.collections.create_collection(
        title=payload.title,
        fee_amount=payload.fee_amount,
        currency=payload.currency,
        tolerance_percent=payload.tolerance_percent,
        reminders_enabled=payload.reminders_enabled,
        created_by=int(actor.id),
    )
    stats = services.collections.collection_stats(int(collection.id))
    logger.info(
        "MiniApp collection created actor_id=%s collection_id=%s",
        actor.id,
        collection.id,
    )
    return collection_out(services, stats)


@router.get(
    "/collections/{collection_id}",
    response_model=MiniAppCollectionOut,
)
def get_collection(
    collection_id: int,
    request: Request,
    services: ServicesDep,
) -> MiniAppCollectionOut:
    require_admin(request)
    stats = services.collections.collection_stats(collection_id)
    return collection_out(services, stats)


@router.patch(
    "/collections/{collection_id}",
    response_model=MiniAppCollectionOut,
)
def update_collection(
    collection_id: int,
    payload: MiniAppCollectionPatch,
    request: Request,
    services: ServicesDep,
) -> MiniAppCollectionOut:
    actor = require_admin(request)
    updates = validated_collection_updates(payload)
    collection = services.collections.update_collection(
        collection_id, **updates
    )
    stats = services.collections.collection_stats(int(collection.id))
    logger.info(
        "MiniApp collection updated actor_id=%s collection_id=%s fields=%s",
        actor.id,
        collection_id,
        sorted(updates),
    )
    return collection_out(services, stats)


# ----------------------------------------------------------------------
# Collection participants
# ----------------------------------------------------------------------
@router.get(
    "/collections/{collection_id}/participants",
    response_model=MiniAppCollectionParticipantPage,
)
def list_collection_participants(
    collection_id: int,
    request: Request,
    services: ServicesDep,
    q: str = Query("", max_length=200),
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> MiniAppCollectionParticipantPage:
    require_admin(request)
    views, total = services.collections.search_participants(
        collection_id, query=q, limit=limit, offset=offset
    )
    return MiniAppCollectionParticipantPage(
        items=[_participant_out(view) for view in views],
        total=total,
    )


@router.post(
    "/collections/{collection_id}/participants",
    response_model=MiniAppCollectionOut,
)
def add_collection_participant(
    collection_id: int,
    payload: MiniAppCollectionParticipantCreate,
    request: Request,
    services: ServicesDep,
) -> MiniAppCollectionOut:
    actor = require_admin(request)
    added = services.collections.add_participant(
        collection_id, payload.user_id
    )
    stats = services.collections.collection_stats(collection_id)
    logger.info(
        "MiniApp collection participant added actor_id=%s collection_id=%s user_id=%s added=%s",
        actor.id,
        collection_id,
        payload.user_id,
        added,
    )
    return collection_out(services, stats)


@router.delete(
    "/collections/{collection_id}/participants/{user_id}",
    status_code=204,
)
def remove_collection_participant(
    collection_id: int,
    user_id: int,
    request: Request,
    services: ServicesDep,
) -> None:
    actor = require_admin(request)
    removed = services.collections.remove_participant(
        collection_id, user_id
    )
    logger.info(
        "MiniApp collection participant removed actor_id=%s collection_id=%s user_id=%s removed=%s",
        actor.id,
        collection_id,
        user_id,
        removed,
    )
    return None


@router.post(
    "/collections/{collection_id}/participants/copy-from/{source_collection_id}",
    response_model=MiniAppCollectionCopyOut,
)
def copy_collection_participants(
    collection_id: int,
    source_collection_id: int,
    request: Request,
    services: ServicesDep,
) -> MiniAppCollectionCopyOut:
    actor = require_admin(request)
    added = services.collections.copy_participants(
        collection_id, source_collection_id
    )
    logger.info(
        "MiniApp collection participants copied actor_id=%s collection_id=%s source_id=%s added=%s",
        actor.id,
        collection_id,
        source_collection_id,
        added,
    )
    return MiniAppCollectionCopyOut(added=added)


# ----------------------------------------------------------------------
# Scoped finance
# ----------------------------------------------------------------------
@router.get(
    "/collections/{collection_id}/summary",
    response_model=MiniAppCollectionSummaryOut,
)
def get_collection_summary(
    collection_id: int,
    request: Request,
    services: ServicesDep,
) -> MiniAppCollectionSummaryOut:
    require_admin(request)
    stats = services.collections.collection_stats(collection_id)
    collection = stats.collection
    fee = services.collections.fee_config_for(collection)
    summary = services.guest_payments.summary(collection_id)
    return MiniAppCollectionSummaryOut(
        id=int(collection.id),
        title=collection.title,
        fee_amount_minor=int(fee.amount_minor),
        fee_amount=format_decimal_plain(fee.amount),
        currency=fee.currency_code,
        tolerance_percent=format_decimal_plain(fee.tolerance_percent),
        reminders_enabled=bool(collection.reminders_enabled),
        unique_payers=summary.unique_payers,
        payments_count=summary.payments_count,
        anonymous_halves=summary.anonymous_halves,
        total_minor=summary.total_minor,
        unpaid_count=stats.unpaid_count,
        participants_count=stats.participants_count,
        paid_count=stats.paid_count,
    )


@router.post(
    "/collections/{collection_id}/manual/lookup",
    response_model=MiniAppCandidateLookupOut,
)
def manual_lookup(
    collection_id: int,
    payload: MiniAppLookupRequest,
    request: Request,
    services: ServicesDep,
) -> MiniAppCandidateLookupOut:
    require_admin(request)
    require_collection_fee(services, collection_id)
    lookup = services.guest_payments_workflow.find_candidate(
        collection_id, payload.query
    )
    return _lookup_out(lookup)


@router.post(
    "/collections/{collection_id}/manual/payments",
    response_model=MiniAppPaymentActionOut,
)
def manual_payment(
    collection_id: int,
    payload: MiniAppManualPaymentRequest,
    request: Request,
    services: ServicesDep,
) -> MiniAppPaymentActionOut:
    actor = require_admin(request)
    fee = require_collection_fee(services, collection_id)
    lookup = services.guest_payments_workflow.find_candidate(
        collection_id, payload.query
    )
    if lookup.status in {"not_found", "not_participant"} or (
        lookup.candidate is None
    ):
        raise HTTPException(
            status_code=404,
            detail=(
                "Пользователь не найден среди участников сбора. "
                "Измените запрос и повторите поиск."
            ),
        )
    if lookup.candidate.user_id != payload.user_id:
        raise HTTPException(
            status_code=409,
            detail="Результат поиска изменился. Повторите поиск.",
        )
    if lookup.status == "already_paid":
        existing = services.guest_payments.get_active_for_user(
            collection_id, lookup.candidate.user_id
        )
        return _action_out(
            services,
            "already_paid",
            int(existing.id) if existing is not None else None,
        )
    result = services.guest_payments_workflow.confirm_manual_payment(
        collection_id,
        payload.query,
        lookup.candidate,
        fee,
        actor_id=int(actor.id),
    )
    logger.info(
        "MiniApp manual payment actor_id=%s collection_id=%s user_id=%s status=%s",
        actor.id,
        collection_id,
        lookup.candidate.user_id,
        result.status,
    )
    return _action_out(
        services,
        result.status,
        int(result.payment.id) if result.payment is not None else None,
    )


@router.post(
    "/collections/{collection_id}/statements/analyze",
    response_model=MiniAppStatementAnalysisOut,
)
async def analyze_statement(
    collection_id: int,
    request: Request,
    services: ServicesDep,
    file: UploadFile = File(...),
) -> MiniAppStatementAnalysisOut:
    require_admin(request)
    fee = require_collection_fee(services, collection_id)
    return await analyze_statement_pdf(services, collection_id, fee, file)


@router.post(
    "/collections/{collection_id}/statements/confirm",
    response_model=MiniAppPaymentActionOut,
)
def confirm_statement_row(
    collection_id: int,
    payload: MiniAppStatementConfirmRequest,
    request: Request,
    services: ServicesDep,
) -> MiniAppPaymentActionOut:
    actor = require_admin(request)
    result = (
        services.guest_payments_workflow.confirm_statement_charge(
            collection_id,
            user_id=payload.user_id,
            amount_minor=payload.amount_minor,
            currency=payload.currency,
            guests_covered=payload.guests_covered,
            details=payload.details,
            actor_id=int(actor.id),
        )
    )
    logger.info(
        "MiniApp statement payment actor_id=%s collection_id=%s user_id=%s guests=%s status=%s",
        actor.id,
        collection_id,
        payload.user_id,
        payload.guests_covered,
        result.status,
    )
    return _action_out(
        services,
        result.status,
        int(result.payment.id) if result.payment is not None else None,
    )


@router.get(
    "/collections/{collection_id}/payments",
    response_model=MiniAppPaymentPage,
)
def list_payments(
    collection_id: int,
    request: Request,
    services: ServicesDep,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> MiniAppPaymentPage:
    require_admin(request)
    _require_collection_or_404(services, collection_id)
    page = services.guest_payments_workflow.list_paid_page(
        collection_id, limit=limit, offset=offset
    )
    return MiniAppPaymentPage(
        items=[_view_out(view) for view in page.items],
        total=page.total,
    )


@router.get(
    "/collections/{collection_id}/unpaid",
    response_model=MiniAppUnpaidPage,
)
def list_unpaid(
    collection_id: int,
    request: Request,
    services: ServicesDep,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> MiniAppUnpaidPage:
    require_admin(request)
    _require_collection_or_404(services, collection_id)
    total = services.guest_payments.count_unpaid_users(collection_id)
    users = services.guest_payments.list_unpaid_users(
        collection_id, limit=limit, offset=offset
    )
    return MiniAppUnpaidPage(
        items=[UserOut.model_validate(user) for user in users],
        total=total,
    )


@router.post(
    "/collections/{collection_id}/unpaid/{user_id}/pay",
    response_model=MiniAppPaymentActionOut,
)
def pay_unpaid_user(
    collection_id: int,
    user_id: int,
    request: Request,
    services: ServicesDep,
) -> MiniAppPaymentActionOut:
    actor = require_admin(request)
    fee = require_collection_fee(services, collection_id)
    user = services.users.get(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if not services.collections.is_participant(collection_id, int(user.id)):
        raise HTTPException(
            status_code=409, detail="Пользователь не участвует в сборе"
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
        collection_id,
        user_id=int(user.id),
        fee=fee,
        actor_id=int(actor.id),
        payer_details=details or f"ID {user.id}",
    )
    logger.info(
        "MiniApp unpaid user payment actor_id=%s collection_id=%s user_id=%s status=%s",
        actor.id,
        collection_id,
        user.id,
        result.status,
    )
    return _action_out(
        services,
        result.status,
        int(result.payment.id) if result.payment is not None else None,
    )


# ----------------------------------------------------------------------
# Payments (global by payment id)
# ----------------------------------------------------------------------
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
        int(view.payment.collection_id),
        payload.query,
        int(view.payment.user_id),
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
    _raise_attach_error(result)
    logger.info(
        "MiniApp second user updated actor_id=%s payment_id=%s user_id=%s status=%s",
        actor.id,
        payment_id,
        payload.user_id,
        result.status,
    )
    view = _active_view_or_404(services, payment_id)
    return _view_out(view)
