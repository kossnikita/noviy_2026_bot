from __future__ import annotations

import asyncio
import inspect
import logging
from typing import Awaitable, Callable, Dict, Optional, Tuple

logger = logging.getLogger("bot.state_timeouts")


class StateTimeoutRegistry:
    """Cancels/arms timeout tasks for user FSM states."""

    def __init__(self) -> None:
        self._tasks: Dict[Tuple[int, int], asyncio.Task[None]] = {}

    def cancel(self, key: Tuple[int, int]) -> None:
        task = self._tasks.pop(key, None)
        if task is not None:
            task.cancel()

    def arm(
        self,
        *,
        key: Tuple[int, int],
        state,
        expected_state: str | None,
        timeout_s: int,
        on_expire: Optional[Callable[[], Awaitable[None] | None]] = None,
    ) -> None:
        self.cancel(key)

        async def _job() -> None:
            try:
                await asyncio.sleep(timeout_s)
                current = await state.get_state()
                if expected_state is None or current == expected_state:
                    await state.clear()
                    if on_expire is not None:
                        try:
                            result = on_expire()
                            if inspect.isawaitable(result):
                                await result
                        except Exception:
                            logger.exception("State timeout callback failed")
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("State timeout job failed")
            finally:
                if self._tasks.get(key) is task:
                    self._tasks.pop(key, None)

        task = asyncio.create_task(_job())
        self._tasks[key] = task

    async def cancel_all(self) -> None:
        tasks = list(self._tasks.values())
        self._tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        for task in tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
