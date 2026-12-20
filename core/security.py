from __future__ import annotations

import hashlib
from typing import Optional


def normalize_token(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    value = raw.strip()
    if value.lower().startswith("bearer "):
        value = value[7:].strip()
    return value or None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
