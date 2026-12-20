from __future__ import annotations

from fastapi import APIRouter, status

from api.deps import ServicesDep
from api.schemas import VoucherMessageCreate, VoucherMessageOut

router = APIRouter(prefix="/slot/voucher-messages", tags=["slot", "voucher"])


@router.post(
    "", response_model=VoucherMessageOut, status_code=status.HTTP_201_CREATED
)
def create_voucher_message(
    payload: VoucherMessageCreate, services: ServicesDep
) -> VoucherMessageOut:
    """Create a new voucher message record (when DM is sent to user)"""
    msg = services.voucher_messages.create_message(
        user_id=int(payload.user_id),
        voucher_code=payload.voucher_code,
        message_id=int(payload.message_id),
    )
    return VoucherMessageOut.model_validate(msg)


@router.get("", response_model=list[VoucherMessageOut])
def list_voucher_messages(
    services: ServicesDep,
    user_id: int | None = None,
    voucher_code: str | None = None,
    active_only: int = 1,
    limit: int = 200,
    offset: int = 0,
) -> list[VoucherMessageOut]:
    """
    List voucher messages.
    Query parameters:
    - user_id: filter by user ID
    - voucher_code: filter by voucher code
    - active_only: if 1, only return records with deleted_at IS NULL (default 1)
    - limit, offset: pagination
    """
    rows = services.voucher_messages.list_messages(
        user_id=user_id,
        voucher_code=voucher_code,
        active_only=int(active_only) == 1,
        limit=int(limit),
        offset=int(offset),
    )
    return [VoucherMessageOut.model_validate(v) for v in rows]


@router.delete("/{message_record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_voucher_message(
    message_record_id: int, services: ServicesDep
) -> None:
    """Mark voucher message record as deleted (soft delete)"""
    services.voucher_messages.mark_deleted(int(message_record_id))
