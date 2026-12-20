from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from api.deps import ServicesDep
from api.schemas import (
    BlacklistByUsername,
    BlacklistByUsernameOut,
    UserCreate,
    UserOut,
    UserUpdate,
)

router = APIRouter()


@router.get("/users", response_model=list[UserOut])
def list_users(services: ServicesDep, limit: int = 100, offset: int = 0):
    return services.users.list_users(limit=limit, offset=offset)


@router.get("/users/{user_id}", response_model=UserOut)
def get_user(user_id: int, services: ServicesDep):
    obj = services.users.get(user_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="User not found")
    return obj


@router.post(
    "/users", response_model=UserOut, status_code=status.HTTP_201_CREATED
)
def create_user(payload: UserCreate, services: ServicesDep):
    return services.users.create_user(
        user_id=payload.id,
        username=payload.username,
        first_name=payload.first_name,
        last_name=payload.last_name,
        is_admin=bool(payload.is_admin),
        is_blacklisted=bool(payload.is_blacklisted),
    )


@router.put("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, payload: UserUpdate, services: ServicesDep):
    return services.users.update_user(
        user_id,
        username=payload.username,
        first_name=payload.first_name,
        last_name=payload.last_name,
        is_admin=payload.is_admin,
        is_blacklisted=payload.is_blacklisted,
    )


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(user_id: int, services: ServicesDep) -> None:
    services.users.delete_user(user_id)
    return None


@router.post(
    "/users/blacklist-by-username", response_model=BlacklistByUsernameOut
)
def blacklist_by_username(
    payload: BlacklistByUsername, services: ServicesDep
) -> BlacklistByUsernameOut:
    updated = services.users.blacklist_by_username(payload.username)
    return BlacklistByUsernameOut(updated=updated)
