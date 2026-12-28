from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.bootstrap import extract_env_token
from core.db import Db
from core.errors import ServiceError
from core.models import ApiToken
from core.security import hash_token

_TOKEN_HASH_RE = re.compile(r"[0-9a-f]{64}")
_MAX_NAME_LENGTH = 100
_LOCK_KEY = "api_tokens"


@dataclass(frozen=True)
class ApiTokenRecord:
    id: int
    name: str
    created_at: datetime
    is_protected: bool


def _env_token_hash() -> str | None:
    token = extract_env_token()
    if not token:
        return None
    return hash_token(token)


def _display_name(row: ApiToken) -> str:
    label = (row.label or "").strip()
    if label:
        return label
    return f"token #{int(row.id)}"


def _validate_name(raw: str) -> str:
    name = (raw or "").strip()
    if not name:
        raise ServiceError(422, "Укажите имя токена")
    if len(name) > _MAX_NAME_LENGTH:
        raise ServiceError(
            422, f"Имя токена не должно быть длиннее {_MAX_NAME_LENGTH} символов"
        )
    if name.startswith("env:"):
        raise ServiceError(
            422, "Имя с префиксом env: зарезервировано для служебных токенов"
        )
    return name


def _validate_token_hash(token_hash: str) -> str:
    if not isinstance(token_hash, str) or not _TOKEN_HASH_RE.fullmatch(
        token_hash
    ):
        raise ServiceError(422, "Хеш токена должен быть 64 hex-символами")
    return token_hash


class ApiTokenService:
    def __init__(self, db: Db):
        self.db = db

    def _record(self, row: ApiToken, env_hash: str | None) -> ApiTokenRecord:
        return ApiTokenRecord(
            id=int(row.id),
            name=_display_name(row),
            created_at=row.created_at,
            is_protected=env_hash is not None
            and row.token_hash == env_hash,
        )

    def list_tokens(self) -> list[ApiTokenRecord]:
        env_hash = _env_token_hash()
        with self.db.session() as s:
            rows = s.scalars(
                select(ApiToken).order_by(
                    ApiToken.created_at.desc(), ApiToken.id.desc()
                )
            ).all()
            return [self._record(row, env_hash) for row in rows]

    def create_token(self, name: str, token_hash: str) -> ApiTokenRecord:
        clean_name = _validate_name(name)
        clean_hash = _validate_token_hash(token_hash)
        env_hash = _env_token_hash()

        def _impl(s: Session) -> ApiTokenRecord:
            duplicate_name = s.scalar(
                select(ApiToken.id).where(ApiToken.label == clean_name)
            )
            if duplicate_name is not None:
                raise ServiceError(
                    409, "Токен с таким именем уже существует"
                )
            duplicate_hash = s.scalar(
                select(ApiToken.id).where(
                    ApiToken.token_hash == clean_hash
                )
            )
            if duplicate_hash is not None:
                raise ServiceError(
                    409, "Токен с таким хешем уже существует"
                )
            row = ApiToken(token_hash=clean_hash, label=clean_name)
            s.add(row)
            s.flush()
            s.refresh(row)
            return self._record(row, env_hash)

        return self.db.run_tx(_impl, keys=(_LOCK_KEY,), retries=4)

    def delete_token(self, token_id: int) -> ApiTokenRecord:
        env_hash = _env_token_hash()

        def _impl(s: Session) -> ApiTokenRecord:
            row = s.get(ApiToken, int(token_id))
            if row is None:
                raise ServiceError(404, "Токен не найден")
            if env_hash is not None and row.token_hash == env_hash:
                raise ServiceError(
                    409,
                    "Токен задан через переменную окружения BOT_API_TOKEN и не может быть удалён",
                )
            record = self._record(row, env_hash)
            s.delete(row)
            return record

        return self.db.run_tx(_impl, keys=(_LOCK_KEY,), retries=4)
