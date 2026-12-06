import io
import wave

import numpy as np
import pytest

from tunescoop.audio import mic
from tunescoop.audio.base import AudioError, MicrophonePermissionError


def test_encode_wav_header_and_frames():
    samples = np.array([0, 1000, -1000, 32767, -32768], dtype=np.int16)
    data = mic.encode_wav(samples, 48000)
    with wave.open(io.BytesIO(data)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 48000)
        assert np.array_equal(np.frombuffer(w.readframes(w.getnframes()), np.int16), samples)


def test_permission_authorized_or_unknown_passes():
    mic.ensure_permission(status_fn=lambda: mic.STATUS_AUTHORIZED)
    mic.ensure_permission(status_fn=lambda: None)


def test_permission_denied_message_names_the_fix():
    with pytest.raises(MicrophonePermissionError) as err:
        mic.ensure_permission(status_fn=lambda: mic.STATUS_DENIED)
    assert "Privacy & Security, Microphone" in str(err.value)
    assert err.value.code == "mic_permission_denied"


def test_permission_restricted_raises():
    with pytest.raises(MicrophonePermissionError):
        mic.ensure_permission(status_fn=lambda: mic.STATUS_RESTRICTED)


def test_permission_not_determined_asks():
    asked = []
    mic.ensure_permission(
        status_fn=lambda: mic.STATUS_NOT_DETERMINED,
        request_fn=lambda t: asked.append(t) or True,
        timeout=5,
    )
    assert asked == [5]
    with pytest.raises(MicrophonePermissionError):
        mic.ensure_permission(
            status_fn=lambda: mic.STATUS_NOT_DETERMINED, request_fn=lambda t: False
        )


def _fake_device(monkeypatch, default_rate, accepted):
    monkeypatch.setattr(
        mic.sd,
        "query_devices",
        lambda device=None, kind=None: {"name": "Fake", "default_samplerate": default_rate},
    )

    def check(device=None, channels=None, samplerate=None, dtype=None):
        if samplerate not in accepted:
            raise mic.sd.PortAudioError("rate not supported")

    monkeypatch.setattr(mic.sd, "check_input_settings", check)


def test_choose_samplerate_prefers_device_default(monkeypatch):
    _fake_device(monkeypatch, 44100.0, {44100, 48000})
    assert mic.choose_samplerate() == 44100


def test_choose_samplerate_falls_back(monkeypatch):
    _fake_device(monkeypatch, 96000.0, {44100})
    assert mic.choose_samplerate() == 44100


def test_choose_samplerate_none_supported(monkeypatch):
    _fake_device(monkeypatch, 16000.0, set())
    with pytest.raises(AudioError):
        mic.choose_samplerate()


class _FakeStream:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, frames):
        return self.data[:frames].reshape(-1, 1), False


def test_all_zero_recording_is_reported_as_permission_problem(monkeypatch):
    monkeypatch.setattr(mic, "ensure_permission", lambda: None)
    monkeypatch.setattr(mic.sd, "InputStream", lambda **kw: _FakeStream(np.zeros(48000, np.int16)))
    source = mic.MicrophoneSource()
    source._samplerate = 48000
    with pytest.raises(MicrophonePermissionError):
        source.record_clip(1.0)


def test_record_clip_returns_wav(monkeypatch):
    monkeypatch.setattr(mic, "ensure_permission", lambda: None)
    noise = np.random.default_rng(0).integers(-500, 500, 48000).astype(np.int16)
    monkeypatch.setattr(mic.sd, "InputStream", lambda **kw: _FakeStream(noise))
    source = mic.MicrophoneSource()
    source._samplerate = 48000
    with wave.open(io.BytesIO(source.record_clip(0.5))) as w:
        assert (w.getframerate(), w.getnframes()) == (48000, 24000)


def test_stream_ring_buffer_returns_latest_samples_across_wrap():
    stream = mic.MicrophoneStream(buffer_seconds=1.0)
    stream.samplerate = 10
    stream._buf = np.zeros(10, np.int16)
    stream._stream = object()  # pretend it is running
    stream._append(np.arange(1, 8, dtype=np.int16))  # 1..7
    assert stream.buffered_seconds() == 0.7
    assert list(stream.latest_samples(0.3)) == [5, 6, 7]
    stream._append(np.arange(8, 14, dtype=np.int16))  # 8..13, wraps
    assert stream.buffered_seconds() == 1.0
    assert list(stream.latest_samples(1.0)) == list(range(4, 14))
    assert list(stream.latest_samples(0.4)) == [10, 11, 12, 13]
    stream._append(np.arange(100, 125, dtype=np.int16))  # longer than the buffer
    assert list(stream.latest_samples(1.0)) == list(range(115, 125))


def test_stream_reports_stall_and_silence(monkeypatch):
    stream = mic.MicrophoneStream(buffer_seconds=1.0)
    stream.samplerate = 10
    stream._buf = np.zeros(10, np.int16)
    stream._stream = object()
    stream._append(np.zeros(10, np.int16))
    with pytest.raises(MicrophonePermissionError):
        stream.latest_samples(1.0)
    stream._last_callback -= 5
    with pytest.raises(AudioError, match="stopped delivering"):
        stream.latest_samples(1.0)
