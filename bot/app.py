from __future__ import annotations

import logging
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from bot.commands import configure_bot_commands
from bot.config import Config, load_config
from bot.context import BotContext
from bot.middlewares.activity import ActivityMiddleware
from bot.middlewares.clear_tracks_wait_on_command import (
    ClearTracksWaitOnCommandMiddleware,
)
from bot.middlewares.command_logging import CommandLoggingMiddleware
from bot.middlewares.guest_payments_commands import (
    ClearGuestPaymentsWaitOnCommandMiddleware,
)
from bot.middlewares.network_error_handler import NetworkErrorMiddleware
from bot.middlewares.registration_required import RegistrationRequiredMiddleware
from bot.plugins.loader import registry
from bot.routers.admin import setup_admin_router
from bot.routers.common import setup_common_router
from bot.routers.group_events import setup_group_router
from bot.routers.unknown_commands import setup_unknown_commands_router
from bot.tasks import start_bot_background_tasks, stop_tasks

logger = logging.getLogger("bot")


def create_bot(ctx: BotContext, *, session_timeout: int = 10) -> Bot:
    cfg: Config = ctx.config or load_config()
    api_server = TelegramAPIServer.from_base(cfg.telegram_api_base_url)
    session = AiohttpSession(api=api_server, timeout=session_timeout)
    return Bot(
        cfg.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        session=session,
    )


def setup_dispatcher(ctx: BotContext) -> Dispatcher:
    services = ctx.services
    users = services.users

    dp = Dispatcher(storage=MemoryStorage())
    dp.error.middleware(NetworkErrorMiddleware())
    dp.message.middleware(CommandLoggingMiddleware())
    dp.message.middleware(ClearTracksWaitOnCommandMiddleware())
    dp.message.middleware(ClearGuestPaymentsWaitOnCommandMiddleware())
    dp.message.middleware(RegistrationRequiredMiddleware(users))
    dp.message.middleware(ActivityMiddleware(users))
    dp.callback_query.middleware(ActivityMiddleware(users))
    dp.callback_query.middleware(RegistrationRequiredMiddleware(users))

    registry.load_all_plugins(ctx)
    logger.info(
        "Loaded %d contest plugin(s), %d system plugin(s)",
        len(registry.plugins),
        len(registry.system_plugins),
    )

    config = ctx.config or load_config()
    common_router = setup_common_router(
        services.users,
        config.admin_id,
        services.settings,
        services.blacklist,
    )
    event_timezone = "UTC"
    if ctx.config is not None:
        event_timezone = ctx.config.event_timezone or "UTC"
    admin_router = setup_admin_router(
        services.users,
        services.chats,
        services.blacklist,
        services.settings,
        admin_service=services.admin,
        timezone_name=event_timezone,
        mini_app_url=config.mini_app_url,
    )
    group_router = setup_group_router(services.chats, services.users)
    unknown_router = setup_unknown_commands_router()

    registry.register_all(common_router, admin_router, group_router)

    dp.include_router(common_router)
    dp.include_router(admin_router)
    dp.include_router(group_router)
    dp.include_router(unknown_router)
    logger.info(
        "Routers included (order): %s",
        " -> ".join(
            [
                common_router.name,
                admin_router.name,
                group_router.name,
                unknown_router.name,
            ]
        ),
    )
    return dp


__all__ = [
    "create_bot",
    "setup_dispatcher",
    "configure_bot_commands",
    "start_bot_background_tasks",
    "stop_tasks",
]
