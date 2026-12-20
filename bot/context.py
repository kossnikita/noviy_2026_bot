from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from bot.config import Config, load_config
from core.context import Services, build_services
from core.db import create_db
from core.env import get_env


@dataclass
class BotContext:
    services: Services
    admin_id: int
    config: Optional[Config] = None

    @property
    def player(self):
        return self.services.player

    @property
    def db(self):
        return self.services.db


def resolve_context(ctx: Optional[BotContext]) -> BotContext:
    if ctx is not None:
        return ctx
    config = load_config()
    db = create_db(
        database_url=get_env("DATABASE_URL") or "",
        db_path=get_env("DB_PATH", "database.sqlite3") or "database.sqlite3",
    )
    services = build_services(db)
    return BotContext(services=services, admin_id=config.admin_id, config=config)
