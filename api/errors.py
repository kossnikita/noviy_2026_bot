from __future__ import annotations

from fastapi import FastAPI, Request
from starlette.responses import JSONResponse

from core.errors import ServiceError


async def service_error_handler(
    request: Request, exc: ServiceError
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code, content={"detail": exc.detail}
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ServiceError, service_error_handler)
