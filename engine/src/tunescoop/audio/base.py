"""Interface every audio source implements."""

from __future__ import annotations

from typing import Protocol


class AudioSource(Protocol):
    def record_clip(self, seconds: float) -> bytes:
        """Record for `seconds` and return a complete WAV file as bytes."""
        ...


class AudioError(RuntimeError):
    """Recording failed. `code` is a short machine-readable reason."""

    code = "audio_error"


class MicrophonePermissionError(AudioError):
    code = "mic_permission_denied"
