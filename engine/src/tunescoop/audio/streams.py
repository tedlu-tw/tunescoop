"""Pick the audio source a session records from."""

from __future__ import annotations

from typing import Literal

from tunescoop.audio.base import StreamingAudioSource
from tunescoop.audio.mic import MicrophoneStream
from tunescoop.audio.system import SystemAudioStream

SourceKind = Literal["mic", "system"]
SOURCES: tuple[SourceKind, ...] = ("mic", "system")


def make_stream(source: SourceKind) -> StreamingAudioSource:
    """`mic` records the microphone; `system` records what the Mac is playing."""
    if source == "system":
        return SystemAudioStream()
    return MicrophoneStream()
