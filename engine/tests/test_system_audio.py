import sys
import time

import pytest

from tunescoop.audio import system
from tunescoop.audio.base import AudioError, SilentClip, SystemAudioUnavailableError


def fake_helper(tmp_path, body):
    """A stand-in for the Swift helper: a Python script with `body` as its code."""
    script = tmp_path / "helper"
    script.write_text(f"#!{sys.executable}\nimport sys, time\nout = sys.stdout.buffer\n{body}\n")
    script.chmod(0o755)
    return script


HEADER = 'out.write(b\'{"samplerate": 1000, "channels": 1, "format": "s16le"}\\n\'); out.flush()'


def wait_for(stream, seconds):
    deadline = time.monotonic() + 5
    while stream.buffered_seconds() < seconds:
        assert time.monotonic() < deadline, "no audio arrived"
        time.sleep(0.01)


def test_parse_header():
    assert (
        system.parse_header(b'{"samplerate": 48000, "channels": 1, "format": "s16le"}\n') == 48000
    )
    with pytest.raises(AudioError):
        system.parse_header(b'{"samplerate": 48000, "channels": 2, "format": "f32le"}\n')
    with pytest.raises(AudioError):
        system.parse_header(b"hello\n")


def test_records_samples_from_the_helper(tmp_path):
    body = f"""{HEADER}
import struct
out.write(struct.pack("<500h", *range(1, 501))); out.flush()
sys.stdin.read()
"""
    with system.SystemAudioStream(helper=fake_helper(tmp_path, body)) as stream:
        wait_for(stream, 0.5)
        assert stream.samplerate == 1000
        assert list(stream.latest_samples(0.003)) == [498, 499, 500]


def test_silence_raises_silent_clip(tmp_path):
    body = f"""{HEADER}
out.write(bytes(1000)); out.flush()
sys.stdin.read()
"""
    with system.SystemAudioStream(helper=fake_helper(tmp_path, body)) as stream:
        wait_for(stream, 0.5)
        with pytest.raises(SilentClip):
            stream.latest_samples(0.5)


def test_helper_exit_mid_session_is_an_audio_error(tmp_path):
    body = f"""{HEADER}
out.write(bytes(range(1, 201)) * 5); out.flush()
sys.stderr.write("tunescoop-system-audio: output closed\\n")
sys.exit(5)
"""
    stream = system.SystemAudioStream(helper=fake_helper(tmp_path, body))
    stream.start()
    try:
        deadline = time.monotonic() + 5
        while stream._process.poll() is None:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        with pytest.raises(AudioError, match="output closed"):
            stream.latest_samples(0.1)
    finally:
        stream.stop()


def test_restart_after_a_format_change_reads_the_new_header(tmp_path):
    # The helper exits with 6 when the tap's format changes; the session then
    # stops and starts the stream, which must take the new sample rate.
    marker = tmp_path / "ran"
    body = f"""from pathlib import Path
marker = Path({str(marker)!r})
if not marker.exists():
    marker.touch()
    {HEADER}
    out.write(bytes(range(1, 201)) * 5); out.flush()
    sys.stderr.write("tunescoop-system-audio: the audio format changed\\n")
    sys.exit(6)
out.write(b'{{"samplerate": 2000, "channels": 1, "format": "s16le"}}\\n'); out.flush()
out.write(bytes(range(1, 201)) * 20); out.flush()
sys.stdin.read()
"""
    stream = system.SystemAudioStream(helper=fake_helper(tmp_path, body))
    stream.start()
    try:
        assert stream.samplerate == 1000
        deadline = time.monotonic() + 5
        while stream._process.poll() is None:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        with pytest.raises(AudioError, match="format changed"):
            stream.latest_samples(0.1)
        stream.stop()
        stream.start()
        assert stream.samplerate == 2000
        wait_for(stream, 1.0)
    finally:
        stream.stop()


def test_old_macos_is_reported_as_unavailable(tmp_path):
    body = 'sys.stderr.write("tunescoop-system-audio: needs macOS 14.2\\n"); sys.exit(2)'
    with pytest.raises(SystemAudioUnavailableError, match="14.2"):
        system.SystemAudioStream(helper=fake_helper(tmp_path, body)).start()


def test_tap_failure_is_reported(tmp_path):
    body = (
        'sys.stderr.write("tunescoop-system-audio: could not create the audio tap (-1)\\n")\n'
        "sys.exit(3)"
    )
    with pytest.raises(AudioError, match="could not create the audio tap"):
        system.SystemAudioStream(helper=fake_helper(tmp_path, body)).start()


def test_missing_helper_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.setenv(system.HELPER_ENV, str(tmp_path / "nothing-here"))
    with pytest.raises(SystemAudioUnavailableError, match="not found"):
        system.SystemAudioStream().start()


def test_stop_ends_the_helper(tmp_path):
    body = f"{HEADER}\nsys.stdin.read()\ntime.sleep(60)"
    stream = system.SystemAudioStream(helper=fake_helper(tmp_path, body))
    stream.start()
    process = stream._process
    stream.stop()
    assert process.poll() is not None
