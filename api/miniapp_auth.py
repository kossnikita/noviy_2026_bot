from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qsl

DEFAULT_INIT_DATA_MAX_AGE_SECONDS = 24 * 60 * 60
MAX_FUTURE_SKEW_SECONDS = 300


class InitDataValidationError(ValueError):
    """Raised when Telegram WebApp initData is missing or invalid."""


@dataclass(frozen=True)
class TelegramWebAppUser:
    id: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None


@dataclass(frozen=True)
class InitDataValidation:
    user: TelegramWebAppUser
    auth_date: int
    query_id: Optional[str] = None


def _parse_pairs(raw_init_data: str) -> dict[str, str]:
    if not isinstance(raw_init_data, str) or not raw_init_data.strip():
        raise InitDataValidationError("empty init data")
    try:
        pairs = parse_qsl(
            raw_init_data.strip(),
            keep_blank_values=True,
            strict_parsing=False,
        )
    except ValueError as exc:
        raise InitDataValidationError("malformed init data") from exc
    result: dict[str, str] = {}
    for key, value in pairs:
        if not key:
            raise InitDataValidationError("empty init data key")
        if key in result:
            raise InitDataValidationError("duplicate init data key")
        result[key] = value
    if not result:
        raise InitDataValidationError("empty init data")
    return result


def _parse_user(raw_user: str) -> TelegramWebAppUser:
    try:
        payload = json.loads(raw_user)
    except (TypeError, ValueError) as exc:
        raise InitDataValidationError("invalid init data user") from exc
    if not isinstance(payload, dict):
        raise InitDataValidationError("invalid init data user")
    user_id = payload.get("id")
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        raise InitDataValidationError("invalid init data user id")
    if user_id <= 0:
        raise InitDataValidationError("invalid init data user id")
    fields: dict[str, Optional[str]] = {}
    for key in ("username", "first_name", "last_name"):
        value = payload.get(key)
        if value is not None and not isinstance(value, str):
            raise InitDataValidationError(f"invalid init data user {key}")
        fields[key] = value
    return TelegramWebAppUser(
        id=int(user_id),
        username=fields["username"],
        first_name=fields["first_name"],
        last_name=fields["last_name"],
    )


def validate_init_data(
    raw_init_data: str,
    *,
    bot_token: str,
    max_age_seconds: int = DEFAULT_INIT_DATA_MAX_AGE_SECONDS,
    now_ts: Optional[int] = None,
) -> InitDataValidation:
    secret = (bot_token or "").strip()
    if not secret:
        raise InitDataValidationError("bot token is not configured")
    pairs = _parse_pairs(raw_init_data)
    received_hash = pairs.get("hash")
    if not received_hash:
        raise InitDataValidationError("missing init data hash")

    data_check_string = "\n".join(
        f"{key}={pairs[key]}"
        for key in sorted(pairs)
        if key != "hash"
    )
    secret_key = hmac.new(
        b"WebAppData",
        secret.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    expected_hash = hmac.new(
        secret_key,
        data_check_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(
        expected_hash, received_hash.strip().lower()
    ):
        raise InitDataValidationError("invalid init data hash")

    raw_auth_date = pairs.get("auth_date")
    if raw_auth_date is None:
        raise InitDataValidationError("missing auth_date")
    try:
        auth_date = int(raw_auth_date)
    except (TypeError, ValueError) as exc:
        raise InitDataValidationError("invalid auth_date") from exc
    now = int(time.time()) if now_ts is None else int(now_ts)
    if auth_date <= 0:
        raise InitDataValidationError("invalid auth_date")
    if auth_date > now + MAX_FUTURE_SKEW_SECONDS:
        raise InitDataValidationError("auth_date is in the future")
    if max_age_seconds > 0 and now - auth_date > int(max_age_seconds):
        raise InitDataValidationError("init data is expired")

    raw_user = pairs.get("user")
    if not raw_user:
        raise InitDataValidationError("missing init data user")
    user = _parse_user(raw_user)
    return InitDataValidation(
        user=user,
        auth_date=auth_date,
        query_id=pairs.get("query_id"),
    )


def build_init_data_for_tests(
    *,
    bot_token: str,
    user: dict,
    auth_date: int,
    query_id: Optional[str] = None,
    extra: Optional[dict[str, str]] = None,
) -> str:
    """Build a correctly signed initData string (used in tests)."""
    from urllib.parse import urlencode

    fields: dict[str, str] = {
        "auth_date": str(int(auth_date)),
        "user": json.dumps(
            user, ensure_ascii=False, separators=(",", ":")
        ),
    }
    if query_id is not None:
        fields["query_id"] = query_id
    if extra:
        fields.update({str(k): str(v) for k, v in extra.items()})
    data_check_string = "\n".join(
        f"{key}={fields[key]}" for key in sorted(fields)
    )
    secret_key = hmac.new(
        b"WebAppData",
        bot_token.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    fields["hash"] = hmac.new(
        secret_key,
        data_check_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return urlencode(fields)


__all__ = [
    "DEFAULT_INIT_DATA_MAX_AGE_SECONDS",
    "InitDataValidation",
    "InitDataValidationError",
    "TelegramWebAppUser",
    "build_init_data_for_tests",
    "validate_init_data",
]
