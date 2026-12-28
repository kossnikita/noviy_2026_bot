from __future__ import annotations

from fastapi import APIRouter

from . import api_tokens, finance, home, tracks, users

router = APIRouter(prefix="/miniapp", tags=["miniapp"])
router.include_router(home.router)
router.include_router(users.router)
router.include_router(tracks.router)
router.include_router(finance.router)
router.include_router(api_tokens.router)

__all__ = ["router"]
