from __future__ import annotations

import base64
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from core.env import get_env

logger = logging.getLogger("spotify.store")


class SpotifyAuthError(Exception):
    pass


env = get_env


def store_path() -> Path:
    p = (env("SPOTIFY_OAUTH_STORE_PATH") or "").strip()
    if p:
        return Path(p)
    data_dir = (env("DATA_DIR") or "/app/data").strip() or "/app/data"
    return Path(data_dir) / "spotify_oauth.json"


@dataclass
class TokenStore:
    refresh_token: str
    access_token: str
    expires_at: float


def read_store() -> TokenStore | None:
    path = store_path()
    try:
        if not path.exists():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        rt = str(raw.get("refresh_token") or "").strip()
        at = str(raw.get("access_token") or "").strip()
        exp = float(raw.get("expires_at") or 0)
        if not rt:
            return None
        return TokenStore(refresh_token=rt, access_token=at, expires_at=exp)
    except Exception:
        return None


def write_store(store: TokenStore) -> None:
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "refresh_token": store.refresh_token,
        "access_token": store.access_token,
        "expires_at": store.expires_at,
        "updated_at": int(time.time()),
    }
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(tmp, path)


def basic_auth_header(client_id: str, client_secret: str) -> str:
    raw = f"{client_id}:{client_secret}".encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def required_oauth_config() -> tuple[str, str, str]:
    client_id = (env("SPOTIFY_CLIENT_ID") or "").strip()
    client_secret = (env("SPOTIFY_CLIENT_SECRET") or "").strip()
    redirect_uri = (env("SPOTIFY_REDIRECT_URI") or "").strip()
    if not client_id or not client_secret:
        raise SpotifyAuthError(
            "Spotify OAuth is not configured "
            "(missing SPOTIFY_CLIENT_ID/SPOTIFY_CLIENT_SECRET)"
        )
    if not redirect_uri:
        raise SpotifyAuthError(
            "Spotify OAuth is not configured (missing SPOTIFY_REDIRECT_URI)"
        )
    return client_id, client_secret, redirect_uri


def refresh_access_token(refresh_token: str) -> TokenStore:
    client_id, client_secret, _redirect_uri = required_oauth_config()
    auth = basic_auth_header(client_id, client_secret)
    r = requests.post(
        "https://accounts.spotify.com/api/token",
        headers={"Authorization": f"Basic {auth}"},
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        timeout=20,
    )
    if not r.ok:
        raise SpotifyAuthError(
            f"Spotify refresh failed: {r.status_code}"
        )
    data: dict[str, Any] = r.json() if r.content else {}
    access_token = str(data.get("access_token") or "").strip()
    expires_in = float(data.get("expires_in") or 3600)
    if not access_token:
        raise SpotifyAuthError("Spotify refresh did not return access_token")
    return TokenStore(
        refresh_token=refresh_token,
        access_token=access_token,
        expires_at=time.time() + expires_in,
    )


def get_valid_access_token() -> str | None:
    """Return a valid Spotify access token or None."""
    try:
        store = read_store()
        if store is None:
            return None
        now = time.time()
        if not store.access_token or now >= (store.expires_at - 30):
            try:
                store = refresh_access_token(store.refresh_token)
                write_store(store)
            except Exception as e:
                logger.warning("Failed to refresh Spotify token: %s", e)
                return None
        return store.access_token
    except Exception as e:
        logger.warning("Failed to read Spotify token: %s", e)
        return None
