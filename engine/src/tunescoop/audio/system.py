"""System audio capture. Planned for Phase 2."""

from __future__ import annotations


class SystemAudioSource:
    def record_clip(self, seconds: float) -> bytes:
        raise NotImplementedError("Phase 2")
