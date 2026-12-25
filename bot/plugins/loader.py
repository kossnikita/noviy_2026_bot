from __future__ import annotations

import asyncio
import importlib
import inspect
import logging
import pkgutil
from typing import Any, Iterator, List

from aiogram import Bot, Router

from .interfaces import ContestPlugin, SystemPlugin


def _instantiate_plugin(plugin_cls: Any, ctx: Any) -> Any:
    if ctx is not None:
        try:
            signature = inspect.signature(plugin_cls)
            params = [
                param
                for param in signature.parameters.values()
                if param.kind
                in (
                    inspect.Parameter.POSITIONAL_ONLY,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    inspect.Parameter.KEYWORD_ONLY,
                )
            ]
            if params:
                return plugin_cls(ctx)
        except (TypeError, ValueError):
            pass
    try:
        return plugin_cls()
    except TypeError:
        if ctx is None:
            raise
        return plugin_cls(ctx)


async def _keep_oneshot_task_alive(task: asyncio.Task[None]) -> None:
    """Run a startup cleanup task and stay alive until runtime shutdown."""
    try:
        await task
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        if not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        raise


class PluginRegistry:
    def __init__(self):
        self.plugins: List[ContestPlugin] = []
        self.system_plugins: List[SystemPlugin] = []
        self._log = logging.getLogger(self.__class__.__name__)

    def _iter_plugin_classes(self, base_pkg: str) -> Iterator[type]:
        try:
            pkg = importlib.import_module(base_pkg)
        except ModuleNotFoundError:
            self._log.info("No plugin package found: %s", base_pkg)
            return
        for _finder, name, _ispkg in pkgutil.iter_modules(
            pkg.__path__, prefix=f"{base_pkg}."
        ):
            module_name = f"{name}.plugin"
            try:
                module = importlib.import_module(module_name)
            except ModuleNotFoundError:
                self._log.warning(
                    "Plugin module not found: %s", module_name
                )
                continue
            plugin_cls = getattr(module, "Plugin", None)
            if plugin_cls is None:
                self._log.warning(
                    "Plugin class not found in module: %s", module_name
                )
                continue
            yield plugin_cls

    def _load_package(self, base_pkg: str, ctx: Any) -> list[Any]:
        loaded: list[Any] = []
        for plugin_cls in self._iter_plugin_classes(base_pkg):
            instance = _instantiate_plugin(plugin_cls, ctx)
            loaded.append(instance)
            self._log.info(
                "Loaded plugin: %s (%s)",
                getattr(instance, "name", "unknown"),
                getattr(instance, "slug", "n/a"),
            )
        return loaded

    def load_contest_plugins(self, ctx: Any = None) -> None:
        self.plugins.extend(
            self._load_package("bot.plugins.contests", ctx)
        )

    def load_system_plugins(self, ctx: Any = None) -> None:
        self.system_plugins.extend(
            self._load_package("bot.plugins.system", ctx)
        )

    def load_all_plugins(self, ctx: Any = None) -> None:
        self.plugins.clear()
        self.system_plugins.clear()
        self.load_contest_plugins(ctx)
        self.load_system_plugins(ctx)

    def register_all(
        self,
        user_router: Router,
        admin_router: Router,
        group_router: Router | None = None,
    ) -> None:
        for plugin in self.plugins:
            plugin.register_user(user_router)
            plugin.register_admin(admin_router)

        for plugin in self.system_plugins:
            plugin.register_user(user_router)
            plugin.register_admin(admin_router)
            if group_router is not None:
                register_group = getattr(plugin, "register_group", None)
                if callable(register_group):
                    try:
                        register_group(group_router)
                    except Exception:
                        self._log.exception(
                            "Failed to register system plugin into group router: %s",
                            getattr(plugin, "name", "unknown"),
                        )

    def start_system_background_tasks(
        self, bot: Bot
    ) -> list[asyncio.Task[None]]:
        tasks: list[asyncio.Task[None]] = []
        for plugin in self.system_plugins:
            start = getattr(plugin, "start", None)
            if not callable(start):
                continue
            try:
                task = start(bot)
            except Exception:
                continue
            if isinstance(task, asyncio.Task):
                if getattr(plugin, "oneshot_start_task", False):
                    task = asyncio.create_task(
                        _keep_oneshot_task_alive(task),
                        name=task.get_name(),
                    )
                tasks.append(task)
        return tasks

    def user_menu_entries(self):
        for plugin in self.plugins:
            yield plugin.user_menu_button()
        for plugin in self.system_plugins:
            button = getattr(plugin, "user_menu_button", None)
            if callable(button):
                value = button()
                if value:
                    yield value

    def admin_menu_entries(self):
        for plugin in self.plugins:
            button = plugin.admin_menu_button()
            if button:
                yield button
        for plugin in self.system_plugins:
            button = getattr(plugin, "admin_menu_button", None)
            if callable(button):
                value = button()
                if value:
                    yield value


registry = PluginRegistry()
