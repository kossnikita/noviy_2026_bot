from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, status

from api.deps import ServicesDep
from api.miniapp_api.common import require_admin
from api.schemas import (
    MiniAppApiTokenCreate,
    MiniAppApiTokenOut,
    MiniAppApiTokenPage,
)
from core.services import ApiTokenRecord, ServiceError

logger = logging.getLogger("api.miniapp")
router = APIRouter()


def _token_out(record: ApiTokenRecord) -> MiniAppApiTokenOut:
    return MiniAppApiTokenOut(
        id=record.id,
        name=record.name,
        created_at=record.created_at,
        is_protected=record.is_protected,
    )


@router.get("/api-tokens", response_model=MiniAppApiTokenPage)
def list_api_tokens(
    request: Request, services: ServicesDep
) -> MiniAppApiTokenPage:
    require_admin(request)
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
    request: Request,
    services: ServicesDep,
) -> MiniAppApiTokenOut:
    actor = require_admin(request)
    try:
        record = services.api_tokens.create_token(
            payload.name, payload.token_hash
        )
    except ServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code, detail=exc.detail
        ) from exc
    logger.info(
        "MiniApp api token created actor_id=%s token_id=%s name=%s",
        actor.id,
        record.id,
        record.name,
    )
    return _token_out(record)


@router.delete(
    "/api-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_api_token(
    token_id: int, request: Request, services: ServicesDep
) -> None:
    actor = require_admin(request)
    try:
        record = services.api_tokens.delete_token(token_id)
    except ServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code, detail=exc.detail
        ) from exc
    logger.info(
        "MiniApp api token deleted actor_id=%s token_id=%s name=%s",
        actor.id,
        record.id,
        record.name,
    )
    return None
