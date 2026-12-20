from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional

from sqlalchemy.orm import Session

from core.models import Setting


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def normalize_username(username: Optional[str]) -> str:
    return (username or "").strip().lstrip("@").lower()


def parse_int(value: Optional[str], default: Optional[int] = None) -> Optional[int]:
    raw = (value or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def setting_value(s: Session, key: str, default: Optional[str] = None) -> Optional[str]:
    row = s.get(Setting, key)
    if row is None:
        return default
    return row.value if row.value is not None else default


def upsert_setting(s: Session, key: str, value: Optional[str]) -> Setting:
    row = s.get(Setting, key)
    if row is None:
        row = Setting(key=key, value=value)
        s.add(row)
    else:
        row.value = value
    return row


