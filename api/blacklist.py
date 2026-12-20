from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from api.deps import ServicesDep
from api.schemas import (
    BlacklistCreate,
    BlacklistOut,
    BlacklistUpdate,
)

router = APIRouter()


@router.get("/blacklist", response_model=list[BlacklistOut])
def list_blacklist(services: ServicesDep, limit: int = 100, offset: int = 0):
    return services.blacklist.list_entries(limit=limit, offset=offset)


@router.get("/blacklist/{tag}", response_model=BlacklistOut)
def get_blacklist(tag: str, services: ServicesDep):
    obj = services.blacklist.get(tag)
    if obj is None:
        raise HTTPException(status_code=404, detail="Tag not found")
    return obj


@router.post(
    "/blacklist",
    response_model=BlacklistOut,
    status_code=status.HTTP_201_CREATED,
)
def create_blacklist(payload: BlacklistCreate, services: ServicesDep):
    return services.blacklist.create(payload.tag, payload.note)


@router.put("/blacklist/{tag}", response_model=BlacklistOut)
def update_blacklist(
    tag: str, payload: BlacklistUpdate, services: ServicesDep
):
    return services.blacklist.update(tag, payload.note)


@router.delete("/blacklist/{tag}", status_code=status.HTTP_204_NO_CONTENT)
def delete_blacklist(tag: str, services: ServicesDep) -> None:
    services.blacklist.delete(tag)
    return None
