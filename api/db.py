"""Database layer (SQLAlchemy + Alembic) compatibility facade."""

from core.db import Db, create_db
from core.repos import BlacklistRepo, ChatRepo, SettingsRepo, SpotifyTracksRepo, UserRepo
from core.startup import init_database

__all__ = [
    "Db",
    "create_db",
    "init_db",
    "UserRepo",
    "ChatRepo",
    "BlacklistRepo",
    "SettingsRepo",
    "SpotifyTracksRepo",
]


def init_db(*, database_url: str, db_path: str) -> Db:
    return init_database(database_url=database_url, db_path=db_path)
