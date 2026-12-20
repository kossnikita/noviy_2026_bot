from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from api.deps import ServicesDep
from api.schemas import (
    CountOut,
    DeletedOut,
    ExistsOut,
    SpotifyTrackCreate,
    SpotifyTrackOut,
    SpotifyTrackUpdate,
)

router = APIRouter()


@router.get("/spotify-tracks", response_model=list[SpotifyTrackOut])
def list_spotify_tracks(
    services: ServicesDep, limit: int = 100, offset: int = 0
):
    return services.tracks.list_tracks(limit=limit, offset=offset)


@router.get("/spotify-tracks/{track_id}", response_model=SpotifyTrackOut)
def get_spotify_track(track_id: int, services: ServicesDep):
    obj = services.tracks.get_track(track_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="Track not found")
    return obj


@router.post(
    "/spotify-tracks",
    response_model=SpotifyTrackOut,
    status_code=status.HTTP_201_CREATED,
)
def create_spotify_track(payload: SpotifyTrackCreate, services: ServicesDep):
    return services.tracks.create_track(
        spotify_id=payload.spotify_id,
        name=payload.name,
        artist=payload.artist,
        url=payload.url,
        added_by=payload.added_by,
    )


@router.put("/spotify-tracks/{track_id}", response_model=SpotifyTrackOut)
def update_spotify_track(
    track_id: int,
    payload: SpotifyTrackUpdate,
    services: ServicesDep,
):
    return services.tracks.update_track(
        track_id,
        spotify_id=payload.spotify_id,
        name=payload.name,
        artist=payload.artist,
        url=payload.url,
        added_by=payload.added_by,
    )


@router.delete(
    "/spotify-tracks/{track_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_spotify_track(track_id: int, services: ServicesDep) -> None:
    services.tracks.delete_track(track_id)
    return None


@router.get("/spotify-tracks/exists/{spotify_id}", response_model=ExistsOut)
def spotify_track_exists(
    spotify_id: str, services: ServicesDep
) -> ExistsOut:
    return ExistsOut(exists=services.tracks.exists_spotify_id(spotify_id))


@router.get(
    "/spotify-tracks/count-by-user/{user_id}", response_model=CountOut
)
def spotify_tracks_count_by_user(
    user_id: int, services: ServicesDep
) -> CountOut:
    return CountOut(count=services.tracks.count_by_user(user_id))


@router.get(
    "/spotify-tracks/by-user/{user_id}",
    response_model=list[SpotifyTrackOut],
)
def list_spotify_tracks_by_user(
    user_id: int,
    services: ServicesDep,
    limit: int = 20,
):
    return services.tracks.list_by_records(user_id, limit=limit)


@router.delete(
    "/spotify-tracks/by-user/{user_id}/{spotify_id}",
    response_model=DeletedOut,
)
def delete_spotify_track_by_user(
    user_id: int,
    spotify_id: str,
    services: ServicesDep,
) -> DeletedOut:
    deleted = services.tracks.delete_track_for_user(user_id, spotify_id)
    return DeletedOut(deleted=deleted)
