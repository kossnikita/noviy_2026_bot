from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from core.db import Db
from core.player import PlayerService
from core.services import (
    BlacklistService,
    ChatService,
    OutboxService,
    PhotoService,
    PrizeService,
    SettingsService,
    TracksService,
    UserService,
    VoucherMessageService,
    VoucherService,
)


@dataclass
class Services:
    db: Db
    users: UserService
    chats: ChatService
    blacklist: BlacklistService
    settings: SettingsService
    tracks: TracksService
    vouchers: VoucherService
    voucher_messages: VoucherMessageService
    outbox: OutboxService
    photos: PhotoService
    prizes: PrizeService
    player: PlayerService


def attach_player(services: Services, player: Optional[PlayerService]) -> Services:
    if player is None:
        return services
    services.tracks.set_notifier(player.notify_tracks_changed)
    player.attach_tracks(services.tracks)
    services.player = player
    return services


def build_services(
    db: Db,
    *,
    photos_dir: Optional[Path | str] = None,
    player: Optional[PlayerService] = None,
) -> Services:
    tracks = TracksService(db)
    resolved_player = player if player is not None else PlayerService(db, tracks)
    services = Services(
        db=db,
        users=UserService(db),
        chats=ChatService(db),
        blacklist=BlacklistService(db),
        settings=SettingsService(db),
        tracks=tracks,
        vouchers=VoucherService(db),
        voucher_messages=VoucherMessageService(db),
        outbox=OutboxService(db),
        photos=PhotoService(db, photos_dir=photos_dir),
        prizes=PrizeService(db),
        player=resolved_player,
    )
    return attach_player(services, resolved_player)
