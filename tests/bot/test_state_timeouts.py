from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.state_timeouts import StateTimeoutRegistry


@pytest.mark.asyncio
async def test_timeout_clears_state_and_runs_expire_callback():
    registry = StateTimeoutRegistry()
    state = SimpleNamespace(
        get_state=AsyncMock(return_value="waiting"),
        clear=AsyncMock(),
    )
    called = asyncio.Event()

    async def on_expire():
        called.set()

    registry.arm(
        key=(1, 2),
        state=state,
        expected_state="waiting",
        timeout_s=0,
        on_expire=on_expire,
    )
    await asyncio.wait_for(called.wait(), timeout=1)
    state.clear.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_timeout_does_not_expire_when_state_changed():
    registry = StateTimeoutRegistry()
    state = SimpleNamespace(
        get_state=AsyncMock(return_value="other"),
        clear=AsyncMock(),
    )
    called = False

    def on_expire():
        nonlocal called
        called = True

    registry.arm(
        key=(3, 4),
        state=state,
        expected_state="waiting",
        timeout_s=0,
        on_expire=on_expire,
    )
    await asyncio.sleep(0.02)
    state.clear.assert_not_awaited()
    assert called is False
