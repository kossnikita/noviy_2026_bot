from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class GuestPaymentsStates(StatesGroup):
    waiting_pdf = State()
    waiting_manual = State()
    waiting_second_user = State()
    waiting_confirm = State()
