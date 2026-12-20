from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

import requests

from core.spotify_store import basic_auth_header

_API_BASE = "https://api.spotify.com/v1"


@dataclass(frozen=True)
class SpotifyTrack:
    spotify_id: str
    name: str
    artist: str
    url: Optional[str]
    duration_ms: int = 0


def _track_from_payload(
    data: dict[str, Any], fallback_id: str | None = None
) -> SpotifyTrack | None:
    spotify_id = data.get("id") or fallback_id
    if not spotify_id:
        return None
    artists = data.get("artists") or []
    artist = ""
    if artists and isinstance(artists[0], dict):
        artist = artists[0].get("name") or ""
    external_urls = data.get("external_urls") or {}
    url = external_urls.get("spotify") if isinstance(external_urls, dict) else None
    return SpotifyTrack(
        spotify_id=str(spotify_id),
        name=data.get("name") or "",
        artist=artist,
        url=url,
        duration_ms=int(data.get("duration_ms") or 0),
    )


class SpotifyClient:
    """Minimal Spotify Web API client (Client Credentials flow)."""

    def __init__(self, client_id: str, client_secret: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self._log = logging.getLogger(self.__class__.__name__)
        self._token: Optional[str] = None
        self._token_exp: float = 0.0

    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def _get_token(self) -> str:
        now = time.time()
        if self._token and now < self._token_exp - 30:
            return self._token
        auth = basic_auth_header(self.client_id, self.client_secret)
        resp = requests.post(
            "https://accounts.spotify.com/api/token",
            headers={"Authorization": f"Basic {auth}"},
            data={"grant_type": "client_credentials"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        self._token = data["access_token"]
        self._token_exp = now + float(data.get("expires_in", 3600))
        self._log.debug("Spotify token refreshed")
        return self._token

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._get_token()}"}

    def _get(
        self, path: str, *, params: Optional[dict[str, Any]] = None
    ) -> dict[str, Any]:
        resp = requests.get(
            f"{_API_BASE}{path}",
            headers=self._headers(),
            params=params,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def parse_spotify_track_id(text: str) -> Optional[str]:
        if not text:
            return None
        value = text.strip()
        if "open.spotify.com/track/" in value:
            try:
                part = value.split("open.spotify.com/track/", 1)[1]
                track_id = part.split("?", 1)[0].split("/", 1)[0]
                return track_id or None
            except Exception:
                return None
        if value.startswith("spotify:track:"):
            return value.split(":")[-1] or None
        return None

    def get_track(self, spotify_id: str) -> SpotifyTrack:
        data = self._get(f"/tracks/{spotify_id}")
        track = _track_from_payload(data, fallback_id=spotify_id)
        if track is None:
            raise ValueError(f"Invalid Spotify track payload: {spotify_id}")
        return track

    def search_tracks(
        self, query: str, *, limit: int = 5
    ) -> list[SpotifyTrack]:
        value = (query or "").strip()
        if not value:
            return []
        safe_limit = max(1, min(int(limit), 10))
        data = self._get(
            "/search",
            params={"type": "track", "limit": safe_limit, "q": value},
        )
        items = ((data.get("tracks") or {}).get("items")) or []
        tracks: list[SpotifyTrack] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            track = _track_from_payload(item)
            if track is not None:
                tracks.append(track)
        return tracks

    def search_track(self, query: str) -> Optional[SpotifyTrack]:
        tracks = self.search_tracks(query, limit=1)
        return tracks[0] if tracks else None
