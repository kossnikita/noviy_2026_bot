from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class AdminStates(StatesGroup):
    waiting_limit = State()
    waiting_duration = State()
    waiting_close_time = State()
    waiting_announce = State()
    waiting_announce_confirm = State()
