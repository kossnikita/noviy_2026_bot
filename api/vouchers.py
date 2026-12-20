from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from api.deps import ServicesDep
from api.schemas import VoucherCreate, VoucherOut, VoucherUse

router = APIRouter(prefix="/slot/voucher", tags=["slot", "voucher"])


@router.get("", response_model=list[VoucherOut])
def list_vouchers(
    services: ServicesDep,
    limit: int = 200,
    offset: int = 0,
    active_only: int = 0,
    user_id: int | None = None,
    code: str | None = None,
) -> list[VoucherOut]:
    vouchers = services.vouchers.list_vouchers(
        limit=int(limit),
        offset=int(offset),
        active_only=int(active_only) == 1,
        user_id=user_id,
        code=code,
    )
    return [VoucherOut.model_validate(v) for v in vouchers]


@router.post(
    "", response_model=VoucherOut, status_code=status.HTTP_201_CREATED
)
def create_voucher(payload: VoucherCreate, services: ServicesDep) -> VoucherOut:
    v = services.vouchers.issue_voucher(
        int(payload.user_id),
        int(payload.issued_by) if payload.issued_by is not None else None,
        int(payload.total_games),
    )
    return VoucherOut.model_validate(v)


@router.put("/{voucher_id}/count", response_model=VoucherOut)
def set_voucher_count(
    voucher_id: int,
    services: ServicesDep,
    add: int | None = None,
    decrease: int | None = None,
    set: int | None = None,
) -> VoucherOut:
    """
    Modify the total games count of a voucher.
    Query parameters:
    - add: increment total_games by this amount
    - decrease: decrement total_games by this amount
    - set: set total_games to this exact value
    Returns 404 if voucher not found.
    """
    v = services.vouchers.set_voucher_count(
        voucher_id, add=add, decrease=decrease, set_value=set
    )
    return VoucherOut.model_validate(v)


@router.put("/{voucher_id}/play", response_model=VoucherOut)
def play_game(voucher_id: int, services: ServicesDep) -> VoucherOut:
    """
    Use a game from the voucher. Decrements remaining games by 1.
    Returns 404 if voucher not found or has no remaining games.
    """
    v = services.vouchers.play_game(voucher_id)
    return VoucherOut.model_validate(v)


@router.post("/used", response_model=VoucherOut)
def mark_voucher_used(payload: VoucherUse) -> VoucherOut:
    """
    DEPRECATED: Use PUT /{voucher_id}/play instead.
    This endpoint is kept for backwards compatibility.
    """
    raise HTTPException(
        status_code=410, detail="Deprecated: use PUT /{voucher_id}/play"
    )
