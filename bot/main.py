from __future__ import annotations

import asyncio
import logging
from bot.app import (
    configure_bot_commands,
    create_bot,
    setup_dispatcher,
    start_bot_background_tasks,
    stop_tasks,
)
from bot.config import load_config
from bot.context import BotContext
from core.context import build_services
from core.logging_config import configure_logging
from core.startup import init_database


async def main() -> None:
    configure_logging(default_level="DEBUG")
    logger = logging.getLogger("bot")

    cfg = load_config()
    db = init_database()
    services = build_services(db)
    ctx = BotContext(services=services, config=cfg)

    bot = create_bot(ctx)
    dp = setup_dispatcher(ctx)
    admin_ids = await asyncio.to_thread(services.users.list_admin_ids)
    await configure_bot_commands(bot, admin_ids)
    await services.player.start()

    background_tasks = start_bot_background_tasks(bot, ctx)
    try:
        await dp.start_polling(bot)
    finally:
        await stop_tasks(background_tasks)
        await services.player.stop()
        await bot.session.close()
        db.engine.dispose()
        logger.info("Polling stopped.")


if __name__ == "__main__":
    asyncio.run(main())
