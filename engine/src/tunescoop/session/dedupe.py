"""Duplicate rules for a listening session.

Two separate rules:
- Repeat: the same recognized track (Shazam key) seen again within the window.
  A clip every few seconds recognizes one song many times, so repeats are
  ignored.
  Every sighting restarts the window, so a long song stays one sighting.
- Already added: a track added earlier in this session, heard again after the
  window. It is skipped as a duplicate without searching Spotify again.
"""

from __future__ import annotations

import time
from collections.abc import Callable


class Deduper:
    def __init__(self, window_seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.window_seconds = window_seconds
        self._clock = clock
        self._last_seen: dict[str, float] = {}
        self._added_keys: set[str] = set()

    def is_repeat(self, shazam_key: str) -> bool:
        last = self._last_seen.get(shazam_key)
        return last is not None and self._clock() - last < self.window_seconds

    def mark_seen(self, shazam_key: str) -> None:
        self._last_seen[shazam_key] = self._clock()

    def was_added(self, shazam_key: str) -> bool:
        return shazam_key in self._added_keys

    def mark_added(self, shazam_key: str) -> None:
        self._added_keys.add(shazam_key)
        self.mark_seen(shazam_key)
