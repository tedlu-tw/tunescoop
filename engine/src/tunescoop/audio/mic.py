"""Microphone capture: mono 16-bit WAV at 44.1 or 48 kHz."""

from __future__ import annotations

import io
import logging
import threading
import time
import wave
from collections.abc import Callable

import numpy as np
import sounddevice as sd

from tunescoop.audio.base import AudioError, MicrophonePermissionError

log = logging.getLogger(__name__)

PREFERRED_RATES = (48000, 44100)
PERMISSION_PROMPT_TIMEOUT_SECONDS = 60.0

PERMISSION_FIX = (
    "Allow microphone access in System Settings, Privacy & Security, Microphone "
    "for the app that runs Tunescoop (your terminal or editor when run from the "
    "command line)."
)

# AVAuthorizationStatus values from AVFoundation.
STATUS_NOT_DETERMINED = 0
STATUS_RESTRICTED = 1
STATUS_DENIED = 2
STATUS_AUTHORIZED = 3


def _av_status() -> int | None:
    """Return the AVFoundation microphone status, or None if pyobjc is unavailable."""
    try:
        import AVFoundation as av  # type: ignore[import-not-found]
    except ImportError:
        return None
    return int(av.AVCaptureDevice.authorizationStatusForMediaType_(av.AVMediaTypeAudio))


def _av_request_access(timeout: float) -> bool:
    """Show the macOS microphone prompt and wait for the answer."""
    import AVFoundation as av  # type: ignore[import-not-found]

    done = threading.Event()
    result = {"granted": False}

    def handler(granted: bool) -> None:
        result["granted"] = bool(granted)
        done.set()

    av.AVCaptureDevice.requestAccessForMediaType_completionHandler_(av.AVMediaTypeAudio, handler)
    if not done.wait(timeout):
        return False
    return result["granted"]


def ensure_permission(
    status_fn: Callable[[], int | None] = _av_status,
    request_fn: Callable[[float], bool] = _av_request_access,
    timeout: float = PERMISSION_PROMPT_TIMEOUT_SECONDS,
) -> None:
    """Raise MicrophonePermissionError unless macOS allows microphone access.

    If the user has not been asked yet, this shows the system prompt and waits.
    """
    status = status_fn()
    if status is None or status == STATUS_AUTHORIZED:
        return
    if status == STATUS_NOT_DETERMINED:
        log.info("Asking macOS for microphone access")
        if request_fn(timeout):
            return
        raise MicrophonePermissionError(f"Microphone access was not granted. {PERMISSION_FIX}")
    if status == STATUS_RESTRICTED:
        raise MicrophonePermissionError(
            "Microphone access is blocked by a device policy (for example, Screen Time "
            "or a management profile)."
        )
    raise MicrophonePermissionError(f"Microphone access is denied. {PERMISSION_FIX}")


def choose_samplerate(device: int | str | None = None) -> int:
    """Pick 44.1 or 48 kHz, preferring the device's own default rate."""
    try:
        info = sd.query_devices(device, kind="input")
    except (ValueError, sd.PortAudioError) as exc:
        raise AudioError(f"No usable input device: {exc}") from exc
    default_rate = int(info["default_samplerate"])
    candidates = [default_rate] if default_rate in PREFERRED_RATES else []
    candidates += [r for r in PREFERRED_RATES if r != default_rate]
    for rate in candidates:
        try:
            sd.check_input_settings(device=device, channels=1, samplerate=rate, dtype="int16")
        except (ValueError, sd.PortAudioError):
            continue
        return rate
    raise AudioError(f"Input device {info['name']!r} supports neither 44.1 nor 48 kHz mono.")


def encode_wav(samples: np.ndarray, samplerate: int) -> bytes:
    """Encode mono int16 samples as a WAV file."""
    pcm = np.ascontiguousarray(samples, dtype=np.int16).reshape(-1)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(samplerate)
        wav.writeframes(pcm.tobytes())
    return buf.getvalue()


def check_not_silent(samples: np.ndarray) -> None:
    """Raise MicrophonePermissionError if every sample is exactly zero.

    A working microphone always has some noise. Exact zeros mean macOS is
    withholding audio, usually because access is denied or the permission
    prompt is still open.
    """
    if not np.any(samples):
        raise MicrophonePermissionError(f"The microphone returned only silence. {PERMISSION_FIX}")


class MicrophoneSource:
    """Records clips from an input device (the system default if `device` is None)."""

    def __init__(self, device: int | str | None = None) -> None:
        self.device = device
        self._samplerate: int | None = None
        self._permission_checked = False

    @property
    def samplerate(self) -> int:
        if self._samplerate is None:
            self._samplerate = choose_samplerate(self.device)
        return self._samplerate

    def record_samples(self, seconds: float) -> np.ndarray:
        """Record and return mono int16 samples."""
        if seconds <= 0:
            raise ValueError("seconds must be positive")
        if not self._permission_checked:
            ensure_permission()
            self._permission_checked = True
        rate = self.samplerate
        frames = int(round(seconds * rate))
        try:
            with sd.InputStream(
                device=self.device, channels=1, samplerate=rate, dtype="int16"
            ) as stream:
                data, overflowed = stream.read(frames)
        except sd.PortAudioError as exc:
            raise AudioError(f"Could not record from the microphone: {exc}") from exc
        if overflowed:
            log.warning("Input overflow while recording; some samples were dropped")
        samples = np.asarray(data, dtype=np.int16).reshape(-1)
        check_not_silent(samples)
        return samples

    def record_clip(self, seconds: float) -> bytes:
        return encode_wav(self.record_samples(seconds), self.samplerate)


class MicrophoneStream:
    """Records continuously into a rolling buffer; clips are cut from its end.

    A session takes clips on a schedule from one open input stream. Clips
    may overlap if the interval is shorter than the clip length.
    """

    # If the audio callback has not run for this long, the device has stopped
    # delivering audio (for example, it was unplugged).
    STALL_SECONDS = 2.0

    def __init__(self, device: int | str | None = None, buffer_seconds: float = 30.0) -> None:
        self.device = device
        self.buffer_seconds = buffer_seconds
        self.samplerate = 0
        self._lock = threading.Lock()
        self._buf = np.zeros(0, dtype=np.int16)
        self._write = 0
        self._filled = 0
        self._last_callback = 0.0
        self._overflows = 0
        self._stream: sd.InputStream | None = None

    def start(self) -> None:
        if self._stream is not None:
            return
        ensure_permission()
        self.samplerate = choose_samplerate(self.device)
        with self._lock:
            self._buf = np.zeros(int(self.buffer_seconds * self.samplerate), dtype=np.int16)
            self._write = 0
            self._filled = 0
            self._last_callback = time.monotonic()
        try:
            stream = sd.InputStream(
                device=self.device,
                channels=1,
                samplerate=self.samplerate,
                dtype="int16",
                callback=self._callback,
            )
            stream.start()
        except sd.PortAudioError as exc:
            raise AudioError(f"Could not open the microphone: {exc}") from exc
        self._stream = stream

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.stop()
            stream.close()
        except sd.PortAudioError as exc:
            log.warning("Error closing the microphone stream: %s", exc)
        if self._overflows:
            log.warning("Input overflowed %d times; some audio was dropped", self._overflows)

    def __enter__(self) -> MicrophoneStream:
        self.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()

    def _callback(
        self, indata: np.ndarray, frames: int, time_info: object, status: sd.CallbackFlags
    ) -> None:
        if status.input_overflow:
            self._overflows += 1
        self._append(indata[:, 0])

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

    def buffered_seconds(self) -> float:
        with self._lock:
            return self._filled / self.samplerate if self.samplerate else 0.0

    def latest_samples(self, seconds: float) -> np.ndarray:
        if self._stream is None:
            raise AudioError("The microphone stream is not running.")
        with self._lock:
            if time.monotonic() - self._last_callback > self.STALL_SECONDS:
                raise AudioError("The microphone stopped delivering audio.")
            n = min(int(round(seconds * self.samplerate)), self._filled)
            start = (self._write - n) % len(self._buf)
            if start + n <= len(self._buf):
                out = self._buf[start : start + n].copy()
            else:
                out = np.concatenate((self._buf[start:], self._buf[: (start + n) - len(self._buf)]))
        if n == 0:
            raise AudioError("No audio has been recorded yet.")
        check_not_silent(out)
        return out

    def latest_clip(self, seconds: float) -> bytes:
        return encode_wav(self.latest_samples(seconds), self.samplerate)
