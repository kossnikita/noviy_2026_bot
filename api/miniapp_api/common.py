from __future__ import annotations

from typing import Optional

from fastapi import HTTPException, Request

from api.miniapp_auth import TelegramWebAppUser
from api.schemas import (
    MiniAppCandidateOut,
    MiniAppFinanceSettingsOut,
    MiniAppFinanceSummaryOut,
    MiniAppPaymentOut,
    MiniAppTrackSettingsOut,
    UserOut,
)
from core.context import Services
from core.env import get_env
from core.services import GuestPaymentsWorkflowService, SettingsService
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


def require_fee_config(services: Services) -> FeeConfig:
    fee = services.settings.get_guest_fee_config()
    if fee is None:
        raise HTTPException(
            status_code=503,
            detail="Финансы не настроены: укажите взнос и отклонение в настройках.",
        )
    return fee


def finance_settings_out(services: Services) -> MiniAppFinanceSettingsOut:
    fee = services.settings.get_guest_fee_config()
    if fee is not None:
        return MiniAppFinanceSettingsOut(
            fee_amount=format_decimal_plain(fee.amount),
            tolerance_percent=format_decimal_plain(fee.tolerance_percent),
            currency=fee.currency_code,
            available=True,
        )
    amount, currency, tolerance = services.settings.get_guest_fee_settings()
    return MiniAppFinanceSettingsOut(
        fee_amount=amount,
        tolerance_percent=tolerance,
        currency=currency,
        available=False,
    )


def finance_summary(services: Services) -> MiniAppFinanceSummaryOut:
    fee = services.settings.get_guest_fee_config()
    summary = services.guest_payments.summary()
    unpaid_count = services.guest_payments.count_unpaid_users()
    if fee is None:
        return MiniAppFinanceSummaryOut(
            available=False,
            unique_payers=summary.unique_payers,
            payments_count=summary.payments_count,
            anonymous_halves=summary.anonymous_halves,
            totals_minor=dict(summary.totals_minor),
            unpaid_count=unpaid_count,
        )
    return MiniAppFinanceSummaryOut(
        available=True,
        fee_amount_minor=fee.amount_minor,
        currency=fee.currency_code,
        tolerance_percent=format_decimal_plain(fee.tolerance_percent),
        unique_payers=summary.unique_payers,
        payments_count=summary.payments_count,
        anonymous_halves=summary.anonymous_halves,
        totals_minor=dict(summary.totals_minor),
        unpaid_count=unpaid_count,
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
