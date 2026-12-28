from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI

from core.context import build_services
from core.env import get_env
from core.player.service import PlayerService
from core.startup import init_database

logger = logging.getLogger("api.lifecycle")


def create_lifespan(*, player: Optional[PlayerService] = None):
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info("API starting")
        if getattr(app.state, "db", None) is None:
            database_url = get_env("DATABASE_URL") or ""
            db_path = get_env("DB_PATH", "database.sqlite3") or "database.sqlite3"
            app.state.db = init_database(
                database_url=database_url, db_path=db_path
            )
            logger.info("DB initialized for API (db_path=%s)", db_path)
        try:
            if getattr(app.state, "services", None) is None:
                app.state.services = build_services(
                    app.state.db, player=player
                )
            app.state.player = app.state.services.player
            await app.state.services.player.start()
        except Exception:
            logger.exception("Failed to initialize API services")
        yield
        logger.info("API stopping")
        for name in ("pads_ws_manager", "td_ws_manager"):
            manager = getattr(app.state, name, None)
            if manager is not None:
                try:
                    await manager.close_all(code=1012)
                except Exception:
                    pass
        try:
            await app.state.services.player.stop()
        except Exception:
            pass

    return lifespan
