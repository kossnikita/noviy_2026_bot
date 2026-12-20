from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status

from api.db_sa import Prize, PrizeWin
from api.deps import ServicesDep
from api.schemas import (
    CountOut,
    DeletedOut,
    PrizeCreate,
    PrizeOut,
    PrizeUpdate,
    PrizeWinOut,
    PrizeWinsCreate,
)

logger = logging.getLogger("api.slot")

router = APIRouter(prefix="/slot", tags=["slot"])


def _prize_to_out(p: Prize) -> PrizeOut:
    return PrizeOut.model_validate(p)


def _win_to_out(win: PrizeWin, prize: Prize) -> PrizeWinOut:
    return PrizeWinOut(
        id=int(win.id),
        user_id=int(win.user_id),
        prize=_prize_to_out(prize),
        won_at=win.won_at,
    )


@router.get("/win", response_model=list[PrizeWinOut])
def list_wins(services: ServicesDep, limit: int = 200, offset: int = 0):
    rows = services.prizes.list_wins(limit=int(limit), offset=int(offset))
    return [_win_to_out(w, p) for (w, p) in rows]


@router.get("/win/by-user/{user_id}", response_model=list[PrizeWinOut])
def list_wins_by_user(
    user_id: int, services: ServicesDep, limit: int = 200, offset: int = 0
):
    rows = services.prizes.list_wins_by_user(
        int(user_id), limit=int(limit), offset=int(offset)
    )
    return [_win_to_out(w, p) for (w, p) in rows]


@router.get("/win/count", response_model=CountOut)
def count_wins(services: ServicesDep):
    return CountOut(count=services.prizes.count_wins())


@router.post(
    "/win",
    response_model=list[PrizeWinOut],
    status_code=status.HTTP_201_CREATED,
)
def create_wins(
    payload: PrizeWinsCreate,
    services: ServicesDep,
    request: Request,
    background_tasks: BackgroundTasks,
) -> list[PrizeWinOut]:
    if not payload.wins:
        raise HTTPException(status_code=422, detail="wins must not be empty")

    created = services.prizes.create_wins(
        [
            {
                "user_id": int(w.user_id),
                "prize_name": w.prize_name,
                "won_at": w.won_at,
            }
            for w in payload.wins
        ]
    )
    results = [_win_to_out(win, prize) for (win, prize) in created]
    for win_out in results:
        background_tasks.add_task(
            _broadcast_slot_win_bg,
            request.app,
            win_out.model_dump(mode="json"),
        )
    return results


async def _broadcast_slot_win_bg(app, win_data: dict) -> None:
    """Background task to broadcast slot win via the main event loop queue."""
    try:
        player = app.state.player
        if hasattr(player, "broadcast_slot_win"):
            await player.broadcast_slot_win(win_data)
        else:  # pragma: no cover - legacy controller fallback
            await _broadcast_slot_win_async(player, win_data)
    except Exception as e:
        logger.warning("Failed to broadcast slot win: %s", e)


async def _broadcast_slot_win_async(ctrl, win_data: dict) -> None:
    """Direct async broadcast helper (kept for tests/legacy callers)."""
    payload = {"type": "slot_win", **win_data}
    dead = []
    for ws in list(ctrl.clients):
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        ctrl.clients.discard(ws)
        remove = getattr(ctrl, "_remove_client_nowait", None)
        if callable(remove):
            try:
                remove(ws)
            except Exception:
                pass


@router.get("/prize", response_model=list[PrizeOut])
def list_prizes(services: ServicesDep, limit: int = 500, offset: int = 0):
    prizes = services.prizes.list_prizes(limit=int(limit), offset=int(offset))
    return [PrizeOut.model_validate(p) for p in prizes]


@router.post(
    "/prize", response_model=PrizeOut, status_code=status.HTTP_201_CREATED
)
def create_prize(payload: PrizeCreate, services: ServicesDep) -> PrizeOut:
    p = services.prizes.create_prize(payload.name, payload.title)
    return PrizeOut.model_validate(p)


@router.get("/prize/{name}", response_model=PrizeOut)
def get_prize(name: str, services: ServicesDep) -> PrizeOut:
    p = services.prizes.get_prize(name)
    return PrizeOut.model_validate(p)


@router.put("/prize/{name}", response_model=PrizeOut)
def update_prize(
    name: str, payload: PrizeUpdate, services: ServicesDep
) -> PrizeOut:
    p = services.prizes.update_prize(name, payload.title)
    return PrizeOut.model_validate(p)


@router.delete("/prize/{name}", response_model=DeletedOut)
def delete_prize(name: str, services: ServicesDep) -> DeletedOut:
    deleted = services.prizes.delete_prize(name)
    return DeletedOut(deleted=deleted)
