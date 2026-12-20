from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from core.context import Services
from core.player.service import PlayerService


def get_services(request: Request) -> Services:
    return request.app.state.services


def get_player(request: Request) -> PlayerService:
    return request.app.state.services.player


ServicesDep = Annotated[Services, Depends(get_services)]
PlayerDep = Annotated[PlayerService, Depends(get_player)]
