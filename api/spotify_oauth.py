from __future__ import annotations

import secrets
import time
from typing import Any
from urllib.parse import urlencode

import requests
from fastapi import APIRouter, HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse

from core.spotify_store import (
    SpotifyAuthError,
    TokenStore,
    basic_auth_header,
    read_store,
    refresh_access_token,
    required_oauth_config,
    store_path,
    write_store,
)

router = APIRouter(tags=["spotify-auth"])

_TokenStore = TokenStore
_read_store = read_store
_write_store = write_store


def _required_oauth_config() -> tuple[str, str, str]:
    try:
        return required_oauth_config()
    except SpotifyAuthError as e:
        raise HTTPException(status_code=500, detail=str(e))


def _refresh_access_token(refresh_token: str) -> TokenStore:
    try:
        return refresh_access_token(refresh_token)
    except SpotifyAuthError as e:
        raise HTTPException(status_code=502, detail=str(e))


def _scopes() -> str:
    # Minimal set for Web Playback SDK + player control + playlist management.
    return " ".join(
        [
            "streaming",
            "user-read-email",
            "user-read-playback-state",
            "user-modify-playback-state",
            "user-read-currently-playing",
            "user-read-private",
            "playlist-read-private",
            "playlist-modify-private",
        ]
    )


@router.get("/spotify/login")
def spotify_login(request: Request) -> RedirectResponse:
    client_id, _client_secret, redirect_uri = _required_oauth_config()

    state = secrets.token_urlsafe(24)

    auth_url = (
        "https://accounts.spotify.com/authorize?"
        + urlencode(
            {
                "client_id": client_id,
                "response_type": "code",
                "redirect_uri": redirect_uri,
                "scope": _scopes(),
                "state": state,
                "show_dialog": "true",
            }
        )
    )

    resp = RedirectResponse(url=auth_url, status_code=302)
    resp.set_cookie(
        "noviy_spotify_state",
        state,
        httponly=True,
        samesite="lax",
        max_age=600,
        path="/",
    )
    return resp


@router.get("/spotify/callback")
def spotify_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    if error:
        return HTMLResponse(
            f"<h3>Spotify authorization failed</h3><pre>{error}</pre>",
            status_code=400,
        )

    if not code:
        return HTMLResponse("<h3>Missing code</h3>", status_code=400)

    cookie_state = (request.cookies.get("noviy_spotify_state") or "").strip()
    if not state or not cookie_state or state != cookie_state:
        return HTMLResponse("<h3>Invalid state</h3>", status_code=400)

    client_id, client_secret, redirect_uri = _required_oauth_config()

    auth = basic_auth_header(client_id, client_secret)
    r = requests.post(
        "https://accounts.spotify.com/api/token",
        headers={"Authorization": f"Basic {auth}"},
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        },
        timeout=20,
    )

    if not r.ok:
        return HTMLResponse(
            f"<h3>Token exchange failed</h3><pre>{r.status_code} {r.text}</pre>",
            status_code=500,
        )

    data: dict[str, Any] = r.json() if r.content else {}
    refresh_token = str(data.get("refresh_token") or "").strip()
    access_token = str(data.get("access_token") or "").strip()
    expires_in = float(data.get("expires_in") or 3600)

    if not refresh_token:
        return HTMLResponse(
            "<h3>No refresh_token received</h3>"
            "<pre>Check that your Spotify app is configured correctly "
            "and you are using Authorization Code flow.</pre>",
            status_code=500,
        )

    expires_at = time.time() + expires_in
    _write_store(
        _TokenStore(
            refresh_token=refresh_token,
            access_token=access_token,
            expires_at=expires_at,
        )
    )

    resp = HTMLResponse(
        "<h3>Spotify connected</h3><p>You can close this tab and reload the overlay.</p>",
        status_code=200,
    )
    resp.delete_cookie("noviy_spotify_state", path="/")
    return resp


@router.get("/spotify/token")
def spotify_token() -> dict[str, Any]:
    store = _read_store()
    if store is None:
        raise HTTPException(
            status_code=409,
            detail="Spotify is not connected. Open /spotify/login to authorize.",
        )

    now = time.time()
    if not store.access_token or now >= (store.expires_at - 30):
        store = _refresh_access_token(store.refresh_token)
        _write_store(store)

    return {
        "access_token": store.access_token,
        "expires_at": int(store.expires_at),
    }


@router.post("/spotify/reset")
def spotify_reset() -> dict[str, Any]:
    path = store_path()
    existed = path.exists()
    try:
        path.unlink(missing_ok=True)
    except Exception:
        pass
    return {"ok": True, "deleted": existed, "path": str(path)}
