from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status

from api.deps import ServicesDep
from api.schemas import (
    MiniAppApiTokenCreate,
    MiniAppApiTokenOut,
    MiniAppApiTokenPage,
)
from core.services import ApiTokenRecord, ServiceError

logger = logging.getLogger("api.api_tokens")
router = APIRouter()


def _token_out(record: ApiTokenRecord) -> MiniAppApiTokenOut:
    return MiniAppApiTokenOut(
        id=record.id,
        name=record.name,
        created_at=record.created_at,
        is_protected=record.is_protected,
    )


@router.get("/api-tokens", response_model=MiniAppApiTokenPage)
def list_api_tokens(services: ServicesDep) -> MiniAppApiTokenPage:
    items = services.api_tokens.list_tokens()
    return MiniAppApiTokenPage(
        items=[_token_out(item) for item in items],
        total=len(items),
    )


@router.post(
    "/api-tokens",
    response_model=MiniAppApiTokenOut,
    status_code=status.HTTP_201_CREATED,
)
def create_api_token(
    payload: MiniAppApiTokenCreate,
    services: ServicesDep,
) -> MiniAppApiTokenOut:
    try:
        record = services.api_tokens.create_token(
            payload.name, payload.token_hash
        )
    except ServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code, detail=exc.detail
        ) from exc
    logger.info(
        "API api token created actor=api token_id=%s name=%s",
        record.id,
        record.name,
    )
    return _token_out(record)


@router.delete(
    "/api-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_api_token(
    token_id: int, services: ServicesDep
) -> None:
    try:
        record = services.api_tokens.delete_token(token_id)
    except ServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code, detail=exc.detail
        ) from exc
    logger.info(
        "API api token deleted actor=api token_id=%s name=%s",
        record.id,
        record.name,
    )
    return None
