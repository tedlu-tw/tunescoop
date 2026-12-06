"""Interface every audio source implements."""

from __future__ import annotations

from typing import Protocol


class AudioSource(Protocol):
    def record_clip(self, seconds: float) -> bytes:
        """Record for `seconds` and return a complete WAV file as bytes."""
        ...


class StreamingAudioSource(Protocol):
    """Keeps recording into a rolling buffer so clips can overlap."""

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def buffered_seconds(self) -> float:
        """Seconds of audio available, up to the buffer size."""
        ...

    def latest_clip(self, seconds: float) -> bytes:
        """Return the most recent `seconds` of audio as a WAV file."""
        ...


class AudioError(RuntimeError):
    """Recording failed. `code` is a short machine-readable reason."""

    code = "audio_error"


class MicrophonePermissionError(AudioError):
    code = "mic_permission_denied"
