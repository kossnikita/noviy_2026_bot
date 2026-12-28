from __future__ import annotations

import asyncio
import hmac
import logging
import time
from typing import Callable

from fastapi import FastAPI, Request, status
from sqlalchemy import select
from starlette.responses import JSONResponse, Response

from core.models import ApiToken
from api.miniapp_auth import (
    InitDataValidationError,
    validate_init_data,
)
from core.env import get_env
from core.security import hash_token, normalize_token

logger = logging.getLogger("api.access")

_PUBLIC_PATHS = {
    "/health",
    "/api/health",
    "/spotify/callback",
    "/api/spotify/callback",
}
_TOKEN_QUERY_PATHS = {
    "/spotify/login",
    "/spotify/token",
    "/spotify/reset",
    "/api/spotify/login",
    "/api/spotify/token",
    "/api/spotify/reset",
}


def extract_http_token(request: Request) -> str | None:
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        value = auth[7:].strip()
        return value if value else None
    header_value = (request.headers.get("x-api-token") or "").strip()
    if header_value:
        return header_value
    if request.url.path in _TOKEN_QUERY_PATHS:
        query_value = (
            request.query_params.get("token")
            or request.query_params.get("api_token")
            or ""
        ).strip()
        if query_value.lower().startswith("bearer "):
            query_value = query_value[7:].strip()
        return query_value if query_value else None
    return None


def check_token_value(db, raw_token: str | None) -> tuple[bool, str | None]:
    token = normalize_token(raw_token)
    if not token:
        return (False, "Missing API token")
    try:
        if db is None:
            return (False, "Unauthorized")
        token_hash = hash_token(token)
        with db.session() as s:
            row = s.scalar(
                select(ApiToken.id).where(ApiToken.token_hash == token_hash)
            )
            if row is None:
                return (False, "Invalid API token")
    except Exception:
        return (False, "Unauthorized")
    return (True, None)


def check_pads_token(raw_token: str | None) -> bool:
    """Check the send-only token of `/ws/pads`; unset means disabled."""
    expected = normalize_token(get_env("PADS_TOKEN"))
    token = normalize_token(raw_token)
    if not expected or not token:
        return False
    return hmac.compare_digest(hash_token(token), hash_token(expected))


def check_http_token(request: Request) -> tuple[bool, str | None]:
    token = extract_http_token(request)
    if not token:
        return (False, "Missing API token")
    return check_token_value(
        getattr(request.app.state, "db", None), token
    )


async def check_miniapp_admin(request: Request) -> tuple[int, str | None]:
    raw_init_data = (
        request.headers.get("x-telegram-init-data") or ""
    ).strip()
    if not raw_init_data:
        return (401, "Missing Telegram init data")
    bot_token = (get_env("BOT_TOKEN") or "").strip()
    if not bot_token:
        logger.warning("MiniApp auth rejected: BOT_TOKEN is not configured")
        return (503, "Mini App authentication is not configured")
    try:
        validation = validate_init_data(
            raw_init_data, bot_token=bot_token
        )
    except InitDataValidationError as exc:
        logger.warning(
            "MiniApp auth rejected path=%s reason=%s",
            request.url.path,
            type(exc).__name__,
        )
        return (401, "Invalid Telegram init data")
    services = getattr(request.app.state, "services", None)
    if services is None:
        logger.warning("MiniApp services unavailable")
        return (503, "Mini App services unavailable")
    try:
        is_admin = await asyncio.to_thread(
            services.users.is_active_admin, validation.user.id
        )
    except Exception:
        logger.exception(
            "MiniApp admin check failed user_id=%s",
            validation.user.id,
        )
        return (503, "Mini App authorization unavailable")
    if not is_admin:
        logger.info(
            "MiniApp access denied user_id=%s: active admin required",
            validation.user.id,
        )
        return (403, "Admin access required")
    request.state.miniapp_auth = validation
    request.state.miniapp_user = validation.user
    return (200, None)


async def auth_middleware(
    request: Request, call_next: Callable
) -> Response:
    path = request.url.path
    if path == "/miniapp" or path.startswith("/miniapp/"):
        code, detail = await check_miniapp_admin(request)
        if code != 200:
            return JSONResponse(
                status_code=code,
                content={"detail": detail or "Unauthorized"},
            )
        return await call_next(request)
    if path in _PUBLIC_PATHS:
        return await call_next(request)
    ok, err = check_http_token(request)
    if not ok:
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": err or "Unauthorized"},
        )
    return await call_next(request)


async def access_log_middleware(
    request: Request, call_next: Callable
) -> Response:
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        logger.exception(
            "%s %s -> 500 (%.1fms)",
            request.method,
            request.url.path,
            elapsed_ms,
        )
        raise
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    logger.info(
        "%s %s -> %s (%.1fms)",
        request.method,
        request.url.path,
        response.status_code,
        elapsed_ms,
    )
    return response


def register_middlewares(app: FastAPI) -> None:
    app.middleware("http")(auth_middleware)
    app.middleware("http")(access_log_middleware)
