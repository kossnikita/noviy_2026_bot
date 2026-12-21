from __future__ import annotations

import asyncio
import logging
from typing import Optional

from aiogram import Bot, Router

from bot.context import BotContext, resolve_context
from bot.integrations.spotify_client import SpotifyClient
from bot.plugins.system.tracks.admin_handlers import register_admin_handlers
from bot.plugins.system.tracks.states import TrackStates
from bot.plugins.system.tracks.tracks_closure import (
    run_tracks_closure_scheduler,
)
from bot.plugins.system.tracks.tracks_duration_check import (
    run_tracks_duration_check_scheduler,
)
from bot.plugins.system.tracks.ui import TRACKS_ADMIN_CB, TRACKS_MENU_CB
from bot.plugins.system.tracks.user_handlers import register_user_handlers
from bot.state_timeouts import StateTimeoutRegistry

_LOG = logging.getLogger("tracks")

# Backward-compatible alias for older imports/tests.
_TrackStates = TrackStates


class Plugin:
    """System plugin: track adding/listing and track settings."""

    name = "Tracks"

    def user_menu_button(self):
        return ("🎵 Треки", TRACKS_MENU_CB)

    def admin_menu_button(self):
        return ("🎵 Треки (настройки)", TRACKS_ADMIN_CB)

    def __init__(self, ctx: Optional[BotContext] = None) -> None:
        self._ctx = resolve_context(ctx)
        if self._ctx.config is None:
            from bot.config import load_config

            self._ctx.config = load_config()
        cfg = self._ctx.config
        self._settings = self._ctx.services.settings
        self._tracks = self._ctx.services.tracks
        self._spotify = SpotifyClient(
            cfg.spotify_client_id, cfg.spotify_client_secret
        )
        self._max_tracks_per_user = 0
        self._admin_id = int(self._ctx.admin_id)
        self._timeouts = StateTimeoutRegistry()
        self._scheduler_task: asyncio.Task[None] | None = None

    def start(self, bot: Bot) -> asyncio.Task[None] | None:
        if (
            self._scheduler_task is not None
            and not self._scheduler_task.done()
        ):
            return self._scheduler_task

        async def _run_all_schedulers() -> None:
            await asyncio.gather(
                run_tracks_closure_scheduler(bot, self._ctx.services),
                run_tracks_duration_check_scheduler(
                    bot,
                    self._tracks,
                    self._spotify,
                    settings=self._settings,
                ),
            )

        self._scheduler_task = asyncio.create_task(_run_all_schedulers())
        return self._scheduler_task

    def register_user(self, router: Router) -> None:
        register_user_handlers(
            router,
            settings=self._settings,
            tracks=self._tracks,
            spotify=self._spotify,
            timeouts=self._timeouts,
            fallback_max_tracks=self._max_tracks_per_user,
        )

    def register_admin(self, router: Router) -> None:
        register_admin_handlers(
            router,
            settings=self._settings,
            admin_id=self._admin_id,
            fallback_max_tracks=self._max_tracks_per_user,
            tracks=self._tracks,
            users=self._ctx.services.users,
        )
