from __future__ import annotations

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger("api.ws_player")

router = APIRouter()


async def _handle_ws_message(player, ws: WebSocket, msg) -> None:
    op = (
        (msg.get("op") or "").strip().lower()
        if isinstance(msg, dict)
        else ""
    )
    if not op:
        await player.send(ws, {"type": "error", "message": "Missing op"})
        return
    if op == "ping":
        await player.send(ws, {"type": "pong"})
        return
    if op in {"get_state", "state"}:
        await player.send(ws, await player.get_state_payload())
        return
    if op in {"get_playlist", "playlist"}:
        await player.send(ws, await player.get_playlist_payload())
        return
    if op in {"refresh_playlist", "refresh"}:
        await player.reload_and_broadcast()
        return
    err = await player.ws_command(op, msg)
    if err is not None:
        await player.send(ws, err)


@router.websocket("/ws/player")
async def ws_player(ws: WebSocket) -> None:
    await ws.accept()
    player = ws.app.state.services.player
    logger.info("WS /ws/player connected client=%s", getattr(ws, "client", None))
    try:
        await player.connect_client(ws)
        while True:
            msg = await ws.receive_json()
            await _handle_ws_message(player, ws, msg)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("WS /ws/player error")
    finally:
        await player.disconnect_client(ws)
        logger.info("WS /ws/player disconnected")
