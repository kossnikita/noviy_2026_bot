from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Request, status

from api.deps import ServicesDep
from api.miniapp_api.common import require_admin
from api.schemas import (
    MiniAppUserCollectionOut,
    MiniAppUserCollectionUpdate,
    MiniAppUserCreate,
    MiniAppUserPage,
    MiniAppUserPatch,
    UserOut,
)
from core.services import ServiceError, UserCollectionState
from core.services.common import normalize_username
from core.services.guest_payments.fee import format_decimal_plain

logger = logging.getLogger("api.miniapp")
router = APIRouter()


def _normalize_name(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _normalize_username_value(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = normalize_username(value)
    return cleaned or None


def _user_not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Пользователь не найден")


@router.get("/users", response_model=MiniAppUserPage)
def list_users(
    request: Request,
    services: ServicesDep,
    q: str = Query("", max_length=200),
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> MiniAppUserPage:
    require_admin(request)
    items, total = services.users.search_users(
        q, limit=limit, offset=offset
    )
    return MiniAppUserPage(
        items=[UserOut.model_validate(item) for item in items],
        total=total,
    )


@router.post(
    "/users", response_model=UserOut, status_code=status.HTTP_201_CREATED
)
def create_user(
    payload: MiniAppUserCreate,
    request: Request,
    services: ServicesDep,
) -> UserOut:
    actor = require_admin(request)
    try:
        user = services.users.create_user(
            user_id=payload.id,
            username=_normalize_username_value(payload.username),
            first_name=_normalize_name(payload.first_name),
            last_name=_normalize_name(payload.last_name),
            is_admin=payload.is_admin,
            is_blacklisted=payload.is_blacklisted,
        )
    except ServiceError as exc:
        if exc.status_code == 409:
            raise HTTPException(
                status_code=409,
                detail="Пользователь с таким ID уже существует",
            ) from exc
        raise
    logger.info(
        "MiniApp user created actor_id=%s user_id=%s is_admin=%s is_blacklisted=%s",
        actor.id,
        payload.id,
        payload.is_admin,
        payload.is_blacklisted,
    )
    return UserOut.model_validate(user)


@router.get("/users/{user_id}", response_model=UserOut)
def get_user(
    user_id: int, request: Request, services: ServicesDep
) -> UserOut:
    require_admin(request)
    user = services.users.get(user_id)
    if user is None:
        raise _user_not_found()
    return UserOut.model_validate(user)


def _user_collection_out(
    services: ServicesDep, state: UserCollectionState
) -> MiniAppUserCollectionOut:
    collection = state.collection
    fee = services.collections.fee_config_for(collection)
    return MiniAppUserCollectionOut(
        id=int(collection.id),
        title=collection.title,
        fee_amount_minor=int(collection.fee_amount_minor),
        fee_amount=format_decimal_plain(fee.amount),
        currency=collection.currency,
        tolerance_percent=format_decimal_plain(fee.tolerance_percent),
        reminders_enabled=bool(collection.reminders_enabled),
        participates=state.participates,
    )


@router.get(
    "/users/{user_id}/collections",
    response_model=list[MiniAppUserCollectionOut],
)
def list_user_collections(
    user_id: int, request: Request, services: ServicesDep
) -> list[MiniAppUserCollectionOut]:
    require_admin(request)
    states = services.collections.list_for_user(user_id)
    return [_user_collection_out(services, state) for state in states]


@router.put(
    "/users/{user_id}/collections/{collection_id}",
    response_model=MiniAppUserCollectionOut,
)
def set_user_collection(
    user_id: int,
    collection_id: int,
    payload: MiniAppUserCollectionUpdate,
    request: Request,
    services: ServicesDep,
) -> MiniAppUserCollectionOut:
    actor = require_admin(request)
    if services.users.get(user_id) is None:
        raise _user_not_found()
    participates = services.collections.set_participation(
        user_id, collection_id, payload.participates
    )
    collection = services.collections.get_collection(collection_id)
    if collection is None:
        raise HTTPException(status_code=404, detail="Сбор не найден")
    logger.info(
        "MiniApp user collection updated actor_id=%s user_id=%s collection_id=%s participates=%s",
        actor.id,
        user_id,
        collection_id,
        participates,
    )
    return _user_collection_out(
        services,
        UserCollectionState(
            collection=collection, participates=participates
        ),
    )


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    payload: MiniAppUserPatch,
    request: Request,
    services: ServicesDep,
) -> UserOut:
    actor = require_admin(request)
    fields = set(payload.model_fields_set)
    if not fields:
        raise HTTPException(status_code=422, detail="Нет изменений для сохранения")

    target = services.users.get(user_id)
    if target is None:
        raise _user_not_found()

    updates: dict = {}
    if "username" in fields:
        updates["username"] = _normalize_username_value(payload.username)
    if "first_name" in fields:
        updates["first_name"] = _normalize_name(payload.first_name)
    if "last_name" in fields:
        updates["last_name"] = _normalize_name(payload.last_name)
    if "is_admin" in fields:
        if payload.is_admin is None:
            raise HTTPException(status_code=422, detail="Укажите значение флага администратора")
        updates["is_admin"] = bool(payload.is_admin)
    if "is_blacklisted" in fields:
        if payload.is_blacklisted is None:
            raise HTTPException(status_code=422, detail="Укажите значение флага блокировки")
        updates["is_blacklisted"] = bool(payload.is_blacklisted)

    try:
        user = services.users.update_user_fields(
            user_id,
            actor_id=int(actor.id),
            **updates,
        )
    except ServiceError as exc:
        if exc.status_code == 404:
            raise _user_not_found() from exc
        raise
    logger.info(
        "MiniApp user updated actor_id=%s user_id=%s fields=%s",
        actor.id,
        user_id,
        sorted(fields),
    )
    return UserOut.model_validate(user)
