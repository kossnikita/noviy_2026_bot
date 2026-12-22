from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from core.db import Db
from core.errors import ServiceError
from core.models import Chat
from core.sqlutil import insert_and_return_scalar, insert_on_conflict_do_nothing

# ---------------------------------------------------------------------------
# Chats
# ---------------------------------------------------------------------------


class ChatService:
    def __init__(self, db: Db):
        self.db = db

    def upsert_chat(self, chat_id: int, chat_type: str, title: Optional[str]) -> None:

        def _impl(s: Session) -> None:
            row_id = insert_on_conflict_do_nothing(
                s,
                Chat,
                {
                    "chat_id": int(chat_id),
                    "type": chat_type,
                    "title": title,
                },
                index_elements=["chat_id"],
                returning=Chat.chat_id,
            ).scalar_one_or_none()
            if row_id is None:
                s.execute(
                    update(Chat)
                    .where(Chat.chat_id == int(chat_id))
                    .values(type=chat_type, title=title)
                )

        self.db.run_tx(_impl, keys=(f"chat:{int(chat_id)}",), retries=3)

    def list_chats(self, limit: int = 100, offset: int = 0) -> list[Chat]:
        with self.db.session() as s:
            stmt = (
                select(Chat)
                .order_by(Chat.chat_id)
                .limit(int(limit))
                .offset(int(offset))
            )
            return list(s.scalars(stmt))

    def group_chat_ids(self) -> list[int]:
        with self.db.session() as s:
            stmt = select(Chat.chat_id).where(
                Chat.type.in_(["group", "supergroup"])
            ).order_by(Chat.chat_id)
            return [int(cid) for cid in s.scalars(stmt)]

    def count(self) -> int:
        with self.db.session() as s:
            stmt = (
                select(func.count())
                .select_from(Chat)
                .where(Chat.type.in_(["group", "supergroup"]))
            )
            return int(s.scalar(stmt) or 0)

    def get(self, chat_id: int) -> Optional[Chat]:
        with self.db.session() as s:
            return s.get(Chat, int(chat_id))

    def create_chat(self, chat_id: int, chat_type: str, title: Optional[str]) -> Chat:
        def _impl(s: Session) -> Chat:
            row_id = insert_and_return_scalar(
                s,
                Chat,
                {"chat_id": int(chat_id), "type": chat_type, "title": title},
                column=Chat.chat_id,
                index_elements=["chat_id"],
            )
            if row_id is None:
                raise ServiceError(409, "Chat already exists")
            row = s.get(Chat, int(chat_id))
            if row is None:
                raise ServiceError(500, "Failed to create chat")
            return row

        return self.db.run_tx(_impl, keys=(f"chat:{int(chat_id)}",), retries=3)

    def update_chat(
        self, chat_id: int, chat_type: Any = ..., title: Any = ...
    ) -> Chat:
        def _impl(s: Session) -> Chat:
            obj = s.get(Chat, int(chat_id))
            if obj is None:
                raise ServiceError(404, "Chat not found")
            if chat_type is not ... and chat_type is not None:
                obj.type = chat_type
            if title is not ... and title is not None:
                obj.title = title
            return obj

        return self.db.run_tx(_impl, keys=(f"chat:{int(chat_id)}",), retries=3)

    def delete_chat(self, chat_id: int) -> None:
        def _impl(s: Session) -> None:
            obj = s.get(Chat, int(chat_id))
            if obj is None:
                raise ServiceError(404, "Chat not found")
            s.delete(obj)

        self.db.run_tx(_impl, keys=(f"chat:{int(chat_id)}",), retries=3)


