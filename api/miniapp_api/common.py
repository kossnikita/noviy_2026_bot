from __future__ import annotations

from typing import Optional

from fastapi import HTTPException, Request

from api.miniapp_auth import TelegramWebAppUser
from api.schemas import (
    MiniAppCandidateOut,
    MiniAppCollectionOut,
    MiniAppFinanceOverviewOut,
    MiniAppPaymentOut,
    MiniAppTrackSettingsOut,
    UserOut,
)
from core.context import Services
from core.env import get_env
from core.services import (
    CollectionStats,
    GuestPaymentsWorkflowService,
    SettingsService,
)
from core.services.guest_payments.fee import FeeConfig, format_decimal_plain
from core.services.guest_payments.workflow import Candidate, PaidPaymentView


def event_timezone() -> str:
    return (get_env("EVENT_TIMEZONE") or "UTC").strip() or "UTC"


def settings_out(snapshot) -> MiniAppTrackSettingsOut:
    return MiniAppTrackSettingsOut(
        max_tracks_per_user=snapshot.max_tracks_per_user,
        max_track_duration_ms=snapshot.max_track_duration_ms,
        tracks_close_at_ts=snapshot.tracks_close_at_ts,
        tracks_closed=snapshot.tracks_closed,
        tracks_accepting_enabled=snapshot.tracks_accepting_enabled,
        tracks_accepting=snapshot.tracks_accepting,
        event_timezone=event_timezone(),
    )


def require_admin(request: Request) -> TelegramWebAppUser:
    validation = getattr(request.state, "miniapp_auth", None)
    user = getattr(validation, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return user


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


def settings_snapshot(
    settings: SettingsService, *, now_ts: int
) -> MiniAppTrackSettingsOut:
    snapshot = settings.get_track_settings(
        fallback_max_tracks=0, now_ts=now_ts
    )
    return settings_out(snapshot)
