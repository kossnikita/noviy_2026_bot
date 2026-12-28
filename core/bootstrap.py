from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import select

from core.constants import SettingKey
from core.db import Db
from core.env import get_env
from core.models import ApiToken, Setting
from core.security import hash_token, normalize_token
from core.sqlutil import insert_on_conflict_do_nothing

logger = logging.getLogger("bootstrap")


def default_settings() -> dict[str, str]:
    max_tracks_raw = get_env("MAX_TRACKS_PER_USER", "5") or "5"
    try:
        max_tracks_per_user = int(max_tracks_raw)
        if max_tracks_per_user < 0:
            max_tracks_per_user = 5
    except Exception:
        logger.error("Invalid MAX_TRACKS_PER_USER value: %r", max_tracks_raw)
        max_tracks_per_user = 5
    return {
        SettingKey.ALLOW_NEW_USERS.value: "1",
        SettingKey.MAX_TRACKS_PER_USER.value: str(max_tracks_per_user),
        SettingKey.TRACKS_CLOSE_AT_TS.value: "",
        SettingKey.TRACKS_CLOSE_ANNOUNCED_FOR_TS.value: "0",
        SettingKey.TRACKS_ACCEPTING_ENABLED.value: "1",
    }


def extract_env_token() -> str | None:
    return normalize_token(get_env("BOT_API_TOKEN"))


@dataclass(frozen=True)
class BootstrapResult:
    settings_created: int
    token_created: bool


def ensure_default_settings(db: Db) -> int:
    settings_created = 0

    def _settings(s):
        nonlocal settings_created
        for key, value in default_settings().items():
            row_id = insert_on_conflict_do_nothing(
                s,
                Setting,
                {"key": key, "value": value},
                index_elements=["key"],
                returning=Setting.key,
            ).scalar_one_or_none()
            if row_id is not None:
                settings_created += 1

    db.run_tx(_settings)
    return settings_created


def bootstrap(db: Db) -> BootstrapResult:
    """Idempotently ensure default settings and the env API token exist."""
    settings_created = ensure_default_settings(db)

    token_created = False
    token = extract_env_token()
    if token:
        token_hash = hash_token(token)

        def _token(s):
            nonlocal token_created
            row_id = insert_on_conflict_do_nothing(
                s,
                ApiToken,
                {
                    "token_hash": token_hash,
                    "label": "env:BOT_API_TOKEN",
                },
                index_elements=["token_hash"],
                returning=ApiToken.id,
            ).scalar_one_or_none()
            token_created = row_id is not None

        db.run_tx(_token)
        logger.info(
            "BOT_API_TOKEN env sync complete (created=%s, token_hash_prefix=%s)",
            token_created,
            token_hash[:8],
        )

    return BootstrapResult(
        settings_created=settings_created, token_created=token_created
    )


def check_api_token(db: Db, token: str | None) -> bool:
    normalized = normalize_token(token)
    if not normalized:
        return False
    token_hash = hash_token(normalized)
    try:
        with db.session() as s:
            row = s.scalar(
                select(ApiToken.id).where(ApiToken.token_hash == token_hash)
            )
            return row is not None
    except Exception:
        return False
