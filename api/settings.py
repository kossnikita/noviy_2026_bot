from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from api.deps import ServicesDep
from api.schemas import SettingOut, SettingUpsert

router = APIRouter()


@router.get("/settings", response_model=list[SettingOut])
def list_settings(services: ServicesDep, limit: int = 200, offset: int = 0):
    return services.settings.list_settings(limit=limit, offset=offset)


@router.get("/settings/{key}", response_model=SettingOut)
def get_setting(key: str, services: ServicesDep):
    obj = services.settings.get_setting(key)
    if obj is None:
        raise HTTPException(status_code=404, detail="Setting not found")
    return obj


@router.put("/settings/{key}", response_model=SettingOut)
def upsert_setting(key: str, payload: SettingUpsert, services: ServicesDep):
    return services.settings.upsert_setting(key, payload.value)


@router.delete("/settings/{key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_setting(key: str, services: ServicesDep) -> None:
    services.settings.delete_setting(key)
    return None
