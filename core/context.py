from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from core.db import Db
from core.media_processing import MediaProcessor
from core.player import PlayerService
from core.services import (
    AdminService,
    ApiTokenService,
    BlacklistService,
    ChatService,
    CollectionService,
    GuestPaymentService,
    GuestPaymentsWorkflowService,
    OutboxService,
    PhotoService,
    PrizeService,
    SettingsService,
    TdEventBus,
    TdService,
    TracksService,
    UserService,
    VoucherMessageService,
    VoucherService,
)
from core.storage import MediaStorage


@dataclass
class Services:
    db: Db
    users: UserService
    chats: ChatService
    collections: CollectionService
    guest_payments: GuestPaymentService
    guest_payments_workflow: GuestPaymentsWorkflowService
    blacklist: BlacklistService
    settings: SettingsService
    admin: AdminService
    api_tokens: ApiTokenService
    tracks: TracksService
    vouchers: VoucherService
    voucher_messages: VoucherMessageService
    outbox: OutboxService
    photos: PhotoService
    prizes: PrizeService
    player: PlayerService
    td: TdService
    td_bus: TdEventBus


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
    storage: Optional[MediaStorage] = None,
    processor: Optional[MediaProcessor] = None,
    local_data_dir: Optional[Path | str] = None,
) -> Services:
    tracks = TracksService(db)
    td = TdService(db)
    td_bus = TdEventBus()
    td.set_notifier(td_bus.notify_threadsafe)
    resolved_player = player if player is not None else PlayerService(db, tracks)
    settings = SettingsService(db)
    users = UserService(db)
    collections = CollectionService(db)
    guest_payments = GuestPaymentService(db)
    services = Services(
        db=db,
        users=users,
        chats=ChatService(db),
        collections=collections,
        guest_payments=guest_payments,
        guest_payments_workflow=GuestPaymentsWorkflowService(
            guest_payments, users, collections
        ),
        blacklist=BlacklistService(db),
        settings=settings,
        admin=AdminService(db, settings=settings),
        api_tokens=ApiTokenService(db),
        tracks=tracks,
        vouchers=VoucherService(db),
        voucher_messages=VoucherMessageService(db),
        outbox=OutboxService(db),
        photos=PhotoService(
            db,
            photos_dir=photos_dir,
            storage=storage,
            processor=processor,
            local_data_dir=local_data_dir,
            td=td,
        ),
        prizes=PrizeService(db),
        player=resolved_player,
        td=td,
        td_bus=td_bus,
    )
    td.set_media_url_resolver(services.photos.media_url)
    return attach_player(services, resolved_player)
