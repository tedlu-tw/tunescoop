"""The Mac's own audio, recorded by the TunescoopSystemAudio helper.

The helper (app/Sources/TunescoopSystemAudio) taps the output of every
process with Core Audio, which needs macOS 14.2 or later. It writes one JSON
header line, then mono 16-bit samples, to its standard output. This module
runs it and keeps the samples in a rolling buffer.

The menu bar app passes the helper's path in TUNESCOOP_SYSTEM_AUDIO_HELPER.
From the command line, the debug build in app/.build is used if it exists.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
from pathlib import Path

import numpy as np

from tunescoop.audio.base import AudioError, SilentClip, SystemAudioUnavailableError
from tunescoop.audio.mic import encode_wav
from tunescoop.audio.rolling import RollingStream

log = logging.getLogger(__name__)

HELPER_ENV = "TUNESCOOP_SYSTEM_AUDIO_HELPER"
HELPER_NAME = "TunescoopSystemAudio"
HEADER_TIMEOUT_SECONDS = 10.0
CHUNK_BYTES = 9600  # 0.1 s at 48 kHz

# The helper's exit status when macOS is older than 14.2.
EXIT_UNSUPPORTED = 2


def find_helper() -> Path | None:
    """The helper's path: from the environment, else the repo's debug build."""
    if value := os.environ.get(HELPER_ENV):
        path = Path(value)
        return path if path.is_file() else None
    repo = Path(__file__).resolve().parents[4]
    for build in ("debug", "release"):
        path = repo / "app" / ".build" / build / HELPER_NAME
        if path.is_file():
            return path
    return None


def parse_header(line: bytes) -> int:
    """Return the sample rate from the helper's header line."""
    try:
        header = json.loads(line)
        rate = int(header["samplerate"])
        if header.get("channels") != 1 or header.get("format") != "s16le" or rate <= 0:
            raise ValueError(header)
    except (ValueError, KeyError, TypeError) as exc:
        raise AudioError(f"The system audio helper sent an unexpected header: {line!r}") from exc
    return rate


class SystemAudioStream(RollingStream):
    """Records what the Mac is playing into a rolling buffer."""

    input_name = "The Mac's audio"

    def __init__(self, helper: Path | None = None, buffer_seconds: float = 30.0) -> None:
        super().__init__(buffer_seconds)
        self.helper = helper
        self._process: subprocess.Popen[bytes] | None = None
        self._reader: threading.Thread | None = None

    def _running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self) -> None:
        if self._process is not None:
            return
        helper = self.helper or find_helper()
        if helper is None:
            raise SystemAudioUnavailableError(
                "Recording the Mac's audio is not available: the helper program was not found."
            )
        try:
            process = subprocess.Popen(
                [str(helper)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError as exc:
            raise SystemAudioUnavailableError(
                f"Could not start the system audio helper: {exc}"
            ) from exc
        assert process.stdout is not None

        header: list[bytes] = []
        reading = threading.Thread(target=lambda: header.append(process.stdout.readline()))
        reading.start()
        reading.join(HEADER_TIMEOUT_SECONDS)
        if not header or not header[0]:
            self._end(process)
            raise self._failure(process)
        self._reset(parse_header(header[0]))

        self._process = process
        self._reader = threading.Thread(target=self._read, args=(process,), daemon=True)
        self._reader.start()

    def _read(self, process: subprocess.Popen[bytes]) -> None:
        assert process.stdout is not None
        leftover = b""
        while chunk := process.stdout.read1(CHUNK_BYTES):
            data = leftover + chunk
            usable = len(data) - len(data) % 2
            leftover = data[usable:]
            if usable:
                self._append(np.frombuffer(data[:usable], dtype="<i2").astype(np.int16))

    def _failure(self, process: subprocess.Popen[bytes]) -> AudioError:
        status = process.poll()
        detail = process.stderr.read().decode(errors="replace").strip() if process.stderr else ""
        detail = detail.removeprefix("tunescoop-system-audio: ")
        if status == EXIT_UNSUPPORTED:
            return SystemAudioUnavailableError(
                "Recording the Mac's audio needs macOS 14.2 or later."
            )
        return AudioError(f"Could not record the Mac's audio: {detail or 'no response'}.")

    @staticmethod
    def _end(process: subprocess.Popen[bytes]) -> None:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        self._end(process)
        if self._reader is not None:
            self._reader.join(timeout=2)
            self._reader = None
        for pipe in (process.stdin, process.stdout, process.stderr):
            if pipe is not None:
                pipe.close()

    def __enter__(self) -> SystemAudioStream:
        self.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()

    def latest_samples(self, seconds: float) -> np.ndarray:
        if self._process is not None and self._process.poll() is not None:
            raise self._failure(self._process)
        out = self._latest(seconds)
        if not np.any(out):
            raise SilentClip("No sound from the Mac.")
        return out

    def latest_clip(self, seconds: float) -> bytes:
        return encode_wav(self.latest_samples(seconds), self.samplerate)
