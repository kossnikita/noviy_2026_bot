from __future__ import annotations

from fastapi import APIRouter

from api.deps import PlayerDep

router = APIRouter()


@router.post("/player/play")
async def player_play(player: PlayerDep) -> dict:
    return await player.play()


@router.post("/player/pause")
async def player_pause(player: PlayerDep) -> dict:
    return await player.pause()


@router.post("/player/playlist")
async def player_create_playlist(player: PlayerDep) -> dict:
    return await player.create_playlist()


@router.post("/player/prev")
async def player_prev(player: PlayerDep) -> dict:
    return await player.prev()


@router.post("/player/next")
async def player_next(player: PlayerDep) -> dict:
    return await player.next()


@router.post("/player/sync")
async def player_sync(player: PlayerDep) -> dict:
    """Sync the current playlist to Spotify and optionally start playback."""
    return await player.sync()
