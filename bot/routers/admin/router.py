from __future__ import annotations

from typing import Optional

from aiogram import Router

from bot.routers.admin.blacklist import register_blacklist_handlers
from bot.routers.admin.dashboard import AdminDeps
from bot.routers.admin.panel import register_panel_handlers
from bot.routers.admin.settings_handlers import register_settings_handlers
from bot.routers.admin.tracks_close import register_tracks_close_handlers
from core.services import (
    AdminService,
    BlacklistService,
    ChatService,
    SettingsService,
    UserService,
)


def setup_admin_router(
    user_repo: UserService,
    chat_repo: ChatService,
    blacklist_repo: Optional[BlacklistService] = None,
    settings_repo: Optional[SettingsService] = None,
    *,
    admin_service: Optional[AdminService] = None,
    timezone_name: str = "UTC",
    fallback_max_tracks: int = 0,
    mini_app_url: str = "",
) -> Router:
    router = Router(name="admin")
    resolved_admin = admin_service or AdminService(
        user_repo.db, settings=settings_repo
    )
    deps = AdminDeps(
        users=user_repo,
        chats=chat_repo,
        settings=settings_repo,
        blacklist=blacklist_repo,
        admin=resolved_admin,
        timezone_name=(timezone_name or "UTC").strip() or "UTC",
        fallback_max_tracks=int(fallback_max_tracks),
        mini_app_url=(mini_app_url or "").strip(),
    )
    register_panel_handlers(router, deps=deps)
    register_blacklist_handlers(router, deps=deps)
    register_tracks_close_handlers(router, deps=deps)
    register_settings_handlers(router, deps=deps)
    return router
