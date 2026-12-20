from __future__ import annotations

from typing import Optional

from aiogram import Router

from bot.routers.admin.blacklist import register_blacklist_handlers
from bot.routers.admin.panel import register_panel_handlers
from bot.routers.admin.settings_handlers import register_settings_handlers
from bot.routers.admin.tracks_close import register_tracks_close_handlers
from core.services import (
    BlacklistService,
    ChatService,
    SettingsService,
    UserService,
)


def setup_admin_router(
    user_repo: UserService,
    chat_repo: ChatService,
    admin_id: int,
    blacklist_repo: Optional[BlacklistService] = None,
    settings_repo: Optional[SettingsService] = None,
) -> Router:
    router = Router(name="admin")
    register_panel_handlers(
        router, users=user_repo, chats=chat_repo, admin_id=admin_id
    )
    register_blacklist_handlers(
        router,
        users=user_repo,
        blacklist=blacklist_repo,
        admin_id=admin_id,
    )
    register_tracks_close_handlers(
        router, settings=settings_repo, admin_id=admin_id
    )
    register_settings_handlers(
        router, settings=settings_repo, admin_id=admin_id
    )
    return router
