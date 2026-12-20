from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class TrackStates(StatesGroup):
    waiting_query = State()
    waiting_confirm = State()
