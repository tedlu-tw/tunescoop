"""A rolling buffer of mono 16-bit samples that clips are cut from."""

from __future__ import annotations

import threading
import time

import numpy as np

from tunescoop.audio.base import AudioError


class RollingStream:
    """Base for sources that record continuously into a rolling buffer.

    Subclasses open their input in `start`, call `_reset` with its sample
    rate, and feed samples to `_append`. Clips are cut from the end.
    """

    # If no audio has arrived for this long, the input has stopped.
    STALL_SECONDS = 2.0

    # Used in messages, for example "The microphone stopped delivering audio."
    input_name = "The input"

    def __init__(self, buffer_seconds: float = 30.0) -> None:
        self.buffer_seconds = buffer_seconds
        self.samplerate = 0
        self._lock = threading.Lock()
        self._buf = np.zeros(0, dtype=np.int16)
        self._write = 0
        self._filled = 0
        self._last_callback = 0.0

    def _reset(self, samplerate: int) -> None:
        with self._lock:
            self.samplerate = samplerate
            self._buf = np.zeros(int(self.buffer_seconds * samplerate), dtype=np.int16)
            self._write = 0
            self._filled = 0
            self._last_callback = time.monotonic()

    def _append(self, samples: np.ndarray) -> None:
        with self._lock:
            self._last_callback = time.monotonic()
            size = len(self._buf)
            if size == 0:
                return
            samples = samples[-size:]
            n = len(samples)
            end = self._write + n
            if end <= size:
                self._buf[self._write : end] = samples
            else:
                first = size - self._write
                self._buf[self._write :] = samples[:first]
                self._buf[: n - first] = samples[first:]
            self._write = end % size
            self._filled = min(size, self._filled + n)

    def _running(self) -> bool:
        raise NotImplementedError

    def buffered_seconds(self) -> float:
        with self._lock:
            return self._filled / self.samplerate if self.samplerate else 0.0

    def _latest(self, seconds: float) -> np.ndarray:
        """The most recent `seconds` of samples, without checking for silence."""
        if not self._running():
            raise AudioError(f"{self.input_name} is not running.")
        with self._lock:
            if time.monotonic() - self._last_callback > self.STALL_SECONDS:
                raise AudioError(f"{self.input_name} stopped delivering audio.")
            n = min(int(round(seconds * self.samplerate)), self._filled)
            start = (self._write - n) % len(self._buf)
            if start + n <= len(self._buf):
                out = self._buf[start : start + n].copy()
            else:
                out = np.concatenate((self._buf[start:], self._buf[: (start + n) - len(self._buf)]))
        if n == 0:
            raise AudioError("No audio has been recorded yet.")
        return out
