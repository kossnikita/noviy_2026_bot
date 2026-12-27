from __future__ import annotations

import hmac
import logging
import time
from typing import Callable

from fastapi import FastAPI, Request, status
from sqlalchemy import select
from starlette.responses import JSONResponse, Response

from api.db_sa import ApiToken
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


async def auth_middleware(
    request: Request, call_next: Callable
) -> Response:
    if request.url.path in _PUBLIC_PATHS:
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
