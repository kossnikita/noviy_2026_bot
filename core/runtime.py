from __future__ import annotations

import asyncio
import logging
import signal
from typing import Optional

import uvicorn
from dotenv import load_dotenv

from api.app import create_app
from bot.app import (
    configure_bot_commands,
    create_bot,
    setup_dispatcher,
    start_bot_background_tasks,
    stop_tasks,
)
from bot.config import Config, load_config
from bot.context import BotContext
from core.context import Services, build_services
from core.db import Db
from core.env import get_env
from core.logging_config import configure_logging
from core.startup import init_database as _init_database

logger = logging.getLogger("runtime")


class RuntimeEnvError(RuntimeError):
    pass


def validate_config(cfg: Config) -> None:
    if not cfg.bot_token or not cfg.bot_token.strip():
        raise RuntimeEnvError("BOT_TOKEN is required")
    if int(cfg.admin_id) <= 0:
        raise RuntimeEnvError("ADMIN_ID must be a positive Telegram user ID")


def init_database() -> Db:
    try:
        db = _init_database()
    except RuntimeError as exc:
        raise RuntimeEnvError(str(exc)) from exc
    try:
        url = db.engine.url.render_as_string(hide_password=True)
        logger.info("Database ready: %s", url)
    except Exception:
        logger.info("Database ready")
    return db


async def _cancel_task(task: Optional[asyncio.Task], timeout: float = 10.0) -> None:
    if task is None or task.done():
        return
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        return
    except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
        pass
    if not task.done():
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass


async def _shutdown(
    *,
    dp,
    polling_task: Optional[asyncio.Task],
    server: Optional[uvicorn.Server],
    server_task: Optional[asyncio.Task],
    background_tasks: list[asyncio.Task],
    services: Optional[Services],
    bot,
    db: Optional[Db],
) -> None:
    logger.info("Stopping runtime components...")
    if dp is not None:
        try:
            await dp.stop_polling()
        except Exception:
            pass
    if polling_task is not None and not polling_task.done():
        polling_task.cancel()
        try:
            await polling_task
        except (asyncio.CancelledError, Exception):
            pass
    if server is not None:
        server.should_exit = True
    if server_task is not None:
        await _cancel_task(server_task, timeout=10.0)
    if background_tasks:
        await stop_tasks(background_tasks)
    if services is not None:
        try:
            await services.player.stop()
        except Exception:
            pass
    if bot is not None:
        try:
            await bot.session.close()
        except Exception:
            pass
    if db is not None:
        try:
            await asyncio.to_thread(db.wait_for_idle, 5.0)
        except Exception:
            pass
        try:
            db.engine.dispose()
        except Exception:
            pass
    logger.info("Runtime stopped")


async def run_runtime(
    *,
    cfg: Optional[Config] = None,
    db: Optional[Db] = None,
) -> int:
    """Run API (uvicorn), bot polling and schedulers in one process/loop."""
    load_dotenv(override=False)
    configure_logging()
    if cfg is None:
        cfg = load_config()
    validate_config(cfg)

    services: Optional[Services] = None
    bot = None
    dp = None
    background_tasks: list[asyncio.Task] = []
    server: Optional[uvicorn.Server] = None
    server_task: Optional[asyncio.Task] = None
    polling_task: Optional[asyncio.Task] = None
    exit_code = 0
    stop_event = asyncio.Event()

    try:
        if db is None:
            db = await asyncio.to_thread(init_database)
        services = build_services(db)
        app = create_app(db=db, services=services)
        ctx = BotContext(services=services, config=cfg)
        bot = create_bot(ctx)
        dp = setup_dispatcher(ctx)

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except (NotImplementedError, RuntimeError):
                pass

        await services.player.start()
        admin_ids = await asyncio.to_thread(services.users.list_admin_ids)
        await configure_bot_commands(bot, admin_ids)

        port = int(get_env("APP_PORT", "8080") or "8080")
        config = uvicorn.Config(
            app,
            host="0.0.0.0",
            port=port,
            log_level=None,
            access_log=False,
        )
        server = uvicorn.Server(config)
        setattr(server, "install_signal_handlers", lambda: None)

        server_task = asyncio.create_task(
            server.serve(), name="uvicorn-server"
        )
        background_tasks = start_bot_background_tasks(bot, ctx)
        polling_task = asyncio.create_task(
            dp.start_polling(bot), name="bot-polling"
        )
        logger.info(
            "Runtime started (api_port=%s, admin_id=%s)", port, cfg.admin_id
        )

        stop_task = asyncio.create_task(stop_event.wait(), name="stop-signal")
        named_components = [
            ("uvicorn", server_task),
            ("bot polling", polling_task),
            *[(task.get_name(), task) for task in background_tasks],
        ]
        try:
            done, _pending = await asyncio.wait(
                {stop_task, *[task for _, task in named_components]},
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            if not stop_task.done():
                stop_task.cancel()
                try:
                    await stop_task
                except (asyncio.CancelledError, Exception):
                    pass

        if stop_event.is_set():
            logger.info("Shutdown signal received")
        else:
            exit_code = 1
            for name, task in named_components:
                if task not in done:
                    continue
                if task.cancelled():
                    logger.warning("%s was cancelled", name)
                    continue
                exc = task.exception()
                if exc is not None:
                    logger.error("%s failed: %s", name, exc)
                else:
                    logger.error("%s stopped unexpectedly", name)

    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.exception("Runtime failed to start: %s", e)
        exit_code = 1
    finally:
        await _shutdown(
            dp=dp,
            polling_task=polling_task,
            server=server,
            server_task=server_task,
            background_tasks=background_tasks,
            services=services,
            bot=bot,
            db=db,
        )

    return exit_code


def main() -> int:
    return asyncio.run(run_runtime())


if __name__ == "__main__":
    raise SystemExit(main())
