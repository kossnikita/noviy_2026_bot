from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class PlayerState:
    """In-memory playback state (mutated only while the service lock is held)."""

    playing: bool = False
    index: Optional[int] = None
    playlist: list[dict[str, Any]] = field(default_factory=list)
    version: int = 0
    spotify_playlist_id: Optional[str] = None
    playlist_generation: int = 0
    sync_dirty: bool = False

    def current(self) -> Optional[dict[str, Any]]:
        if self.index is None:
            return None
        if self.index < 0 or self.index >= len(self.playlist):
            return None
        return self.playlist[self.index]

    def snapshot(self) -> dict[str, Any]:
        current = self.current()
        return {
            "type": "state",
            "version": int(self.version),
            "playing": bool(self.playing),
            "index": self.index,
            "current": dict(current) if current is not None else None,
            "playlist": [dict(t) for t in self.playlist],
        }

    def playlist_snapshot(self) -> dict[str, Any]:
        return {
            "type": "playlist",
            "index": self.index,
            "playlist": [dict(t) for t in self.playlist],
        }

    def bump_version(self) -> dict[str, Any]:
        self.version += 1
        return self.snapshot()

    def _mark_generation_changed(self) -> None:
        self.playlist_generation += 1
        self.sync_dirty = True

    def reconcile(self, new_playlist: list[dict[str, Any]]) -> bool:
        """Replace the playlist while preserving the current track by spotify id."""
        current = self.current()
        current_spotify_id = (
            current.get("spotify_id") if isinstance(current, dict) else None
        )
        incoming = [dict(t) for t in new_playlist]
        if not incoming:
            new_index: Optional[int] = None
        elif current_spotify_id:
            found = next(
                (
                    i
                    for i, t in enumerate(incoming)
                    if t.get("spotify_id") == current_spotify_id
                ),
                None,
            )
            if found is not None:
                new_index = found
            else:
                base = self.index if self.index is not None else 0
                new_index = min(max(base, 0), len(incoming) - 1)
        else:
            base = self.index if self.index is not None else 0
            new_index = min(max(base, 0), len(incoming) - 1)

        changed = incoming != self.playlist or new_index != self.index
        self.playlist = incoming
        self.index = new_index
        if changed:
            self._mark_generation_changed()
        return changed

    def start_playing(self) -> None:
        self.playing = True
        if self.index is None and self.playlist:
            self.index = 0

    def stop_playing(self) -> None:
        self.playing = False

    def advance(self, step: int) -> None:
        if not self.playlist:
            return
        if self.index is None:
            self.index = 0
        else:
            self.index = (self.index + step) % len(self.playlist)

    def set_index(self, value: Any) -> Optional[dict[str, Any]]:
        try:
            idx = int(value)
        except Exception:
            return {"type": "error", "message": "Invalid index"}
        if idx < 0 or idx >= len(self.playlist):
            return {"type": "error", "message": "Index out of range"}
        self.index = idx
        return None

    def shuffle(self) -> None:
        if self.playlist:
            random.shuffle(self.playlist)
            self.index = 0
        self._mark_generation_changed()

    def spotify_track_ids(self) -> list[str]:
        return [
            str(t.get("spotify_id"))
            for t in self.playlist
            if t.get("spotify_id")
        ]

    def apply_ws_op(self, op: str, msg: dict[str, Any]) -> Optional[dict[str, Any]]:
        if op == "play":
            self.start_playing()
        elif op == "pause":
            self.stop_playing()
        elif op in {"next", "next_track"}:
            self.advance(1)
        elif op in {"prev", "previous", "prev_track"}:
            self.advance(-1)
        elif op in {"set_index", "seek"}:
            return self.set_index(msg.get("index"))
        else:
            return {"type": "error", "message": f"Unknown op: {op}"}
        return None
