from __future__ import annotations

from collections import OrderedDict


class PhotoDedupCache:
    """Small in-memory cache preventing duplicate photo processing."""

    def __init__(self, *, max_entries: int = 5000):
        self._processed: OrderedDict[str, None] = OrderedDict()
        self._inflight: set[str] = set()
        self._max_entries = max_entries

    def is_seen(self, unique_id: str) -> bool:
        if not unique_id:
            return False
        return unique_id in self._inflight or unique_id in self._processed

    def mark_inflight(self, unique_id: str) -> None:
        if unique_id:
            self._inflight.add(unique_id)

    def unmark_inflight(self, unique_id: str) -> None:
        if unique_id:
            self._inflight.discard(unique_id)

    def mark_processed(self, unique_id: str) -> None:
        if not unique_id:
            return
        self._processed[unique_id] = None
        self._processed.move_to_end(unique_id)
        while len(self._processed) > self._max_entries:
            self._processed.popitem(last=False)
