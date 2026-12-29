from __future__ import annotations

import logging

from dotenv import load_dotenv
from fastapi import FastAPI

from api.auth import register_middlewares
from api.api_tokens import router as api_tokens_router
from api.blacklist import router as blacklist_router
from api.chats import router as chats_router
from api.errors import register_error_handlers
from api.finance import router as finance_router
from api.health import router as health_router
from api.lifespan import create_lifespan
from api.miniapp_api import router as miniapp_router
from api.photos import router as photos_router
from api.player import router as player_router
from api.settings import router as settings_router
from api.slot import router as prizes_router
from api.spotify_oauth import router as spotify_oauth_router
from api.tracks import router as tracks_router
from api.users import router as users_router
from api.voucher_messages import router as voucher_messages_router
from api.vouchers import router as vouchers_router
from api.ws_pads import router as ws_pads_router
from api.ws_player import router as ws_player_router
from api.ws_td import router as ws_td_router
from core.bootstrap import ensure_default_settings
from core.context import Services, attach_player, build_services
from core.db import Db
from core.logging_config import configure_logging

logger = logging.getLogger("api")


def create_app(
    *,
    db: Db | None = None,
    services: Services | None = None,
    player=None,
) -> FastAPI:
    load_dotenv(override=False)
    configure_logging()

    services_were_provided = services is not None
    if services is not None:
        db = services.db
        attach_player(services, player)
    elif db is not None:
        services = build_services(db, player=player)

    app = FastAPI(
        title="noviy_2026_bot API",
        lifespan=create_lifespan(player=player),
    )

    # Route inclusion order is kept stable to preserve the OpenAPI artifact.
    app.include_router(prizes_router)
    app.include_router(vouchers_router)
    app.include_router(voucher_messages_router)
    app.include_router(photos_router)
    app.include_router(spotify_oauth_router)
    app.include_router(player_router)
    app.include_router(health_router)
    app.include_router(users_router)
    app.include_router(chats_router)
    app.include_router(blacklist_router)
    app.include_router(settings_router)
    app.include_router(tracks_router)
    app.include_router(finance_router)
    app.include_router(api_tokens_router)
    app.include_router(miniapp_router)
    app.include_router(ws_player_router)
    app.include_router(ws_td_router)
    app.include_router(ws_pads_router)

    register_middlewares(app)
    register_error_handlers(app)

    if db is not None and services is not None:
        app.state.db = db
        app.state.services = services
        app.state.player = services.player
        if not services_were_provided:
            try:
                ensure_default_settings(db)
            except Exception:
                logger.exception("Failed to ensure default settings")

    return app


app = create_app()
