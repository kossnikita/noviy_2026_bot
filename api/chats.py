from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from api.deps import ServicesDep
from api.schemas import ChatCreate, ChatOut, ChatUpdate, CountOut

router = APIRouter()


@router.get("/chats", response_model=list[ChatOut])
def list_chats(services: ServicesDep, limit: int = 100, offset: int = 0):
    return services.chats.list_chats(limit=limit, offset=offset)


@router.get("/chats/group-ids", response_model=list[int])
def list_group_chat_ids(services: ServicesDep) -> list[int]:
    return services.chats.group_chat_ids()


@router.get("/chats/group-count", response_model=CountOut)
def count_group_chats(services: ServicesDep) -> CountOut:
    return CountOut(count=services.chats.count())


@router.get("/chats/{chat_id}", response_model=ChatOut)
def get_chat(chat_id: int, services: ServicesDep):
    obj = services.chats.get(chat_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    return obj


@router.post(
    "/chats", response_model=ChatOut, status_code=status.HTTP_201_CREATED
)
def create_chat(payload: ChatCreate, services: ServicesDep):
    return services.chats.create_chat(
        payload.chat_id, payload.type, payload.title
    )


@router.put("/chats/{chat_id}", response_model=ChatOut)
def update_chat(chat_id: int, payload: ChatUpdate, services: ServicesDep):
    return services.chats.update_chat(
        chat_id, chat_type=payload.type, title=payload.title
    )


@router.delete("/chats/{chat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chat(chat_id: int, services: ServicesDep) -> None:
    services.chats.delete_chat(chat_id)
    return None
