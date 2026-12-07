import asyncio

import pytest
from spotipy.exceptions import SpotifyException

from tunescoop.audio.base import AudioError, MicrophonePermissionError, SilentClip
from tunescoop.ipc.protocol import (
    ErrorEvent,
    FoundEvent,
    NoMatchEvent,
    ScoopEvent,
    SilenceEvent,
    SkippedEvent,
    StateEvent,
    SummaryEvent,
)
from tunescoop.recognition.base import RecognitionError
from tunescoop.recognition.models import Track
from tunescoop.session.runner import (
    SessionConfig,
    SessionRunner,
    SessionSetupError,
    backoff_seconds,
)
from tunescoop.spotify.matcher import Candidate, MatchResult
from tunescoop.spotify.playlist import AddResult

FAST = dict(clip_seconds=0.02, interval_seconds=0.02, state_every_seconds=0.05)


def track(name):
    return Track(name, "Artist", None, f"key-{name}", None)


class FakeSource:
    def __init__(self, errors=None):
        self.errors = list(errors or [])
        self.started = 0
        self.stopped = 0

    def start(self):
        self.started += 1

    def stop(self):
        self.stopped += 1

    def buffered_seconds(self):
        return 10.0

    def latest_clip(self, seconds):
        if self.errors:
            err = self.errors.pop(0)
            if err:
                raise err
        return b"wav"


class ScriptedRecognizer:
    """Returns scripted results; requests stop on the last one."""

    def __init__(self, script):
        self.script = list(script)
        self.runner = None

    async def recognize(self, wav):
        item = self.script.pop(0)
        if not self.script:
            self.runner.request_stop()
        if isinstance(item, Exception):
            raise item
        return item

    async def close(self):
        pass


class FakeTarget:
    def __init__(self, unknown=(), in_playlist=(), add_errors=None, prepare_error=None):
        self.unknown = set(unknown)
        self.in_playlist = {f"uri:{n}" for n in in_playlist}
        self.add_errors = list(add_errors or [])
        self.prepare_error = prepare_error
        self.added = []

    def prepare(self):
        if self.prepare_error:
            raise self.prepare_error

    def find(self, t):
        if t.title in self.unknown:
            return MatchResult(None, "no acceptable match (title differs)")
        return MatchResult(Candidate(f"uri:{t.title}", t.title, ("Artist",), None), "ISRC match")

    def add(self, cand):
        if self.add_errors:
            raise self.add_errors.pop(0)
        if cand.uri in self.in_playlist:
            return AddResult(False, "already in playlist")
        self.in_playlist.add(cand.uri)
        self.added.append(cand.uri)
        return AddResult(True, "added")


def run_session(script, duration=5.0, source=None, target=None, list_only=False, **cfg):
    events = []
    recognizer = ScriptedRecognizer(script)
    runner = SessionRunner(
        SessionConfig(
            duration_seconds=duration, playlist_id=None if list_only else "pl", **{**FAST, **cfg}
        ),
        source=source or FakeSource(),
        recognizer=recognizer,
        target=None if list_only else (target or FakeTarget()),
        emit=events.append,
    )
    recognizer.runner = runner
    summary = asyncio.run(asyncio.wait_for(runner.run(), 10))
    return events, summary


def of(events, kind):
    return [e for e in events if isinstance(e, kind)]


def test_adds_each_song_once_and_ignores_repeats():
    a, b = track("A"), track("B")
    events, summary = run_session([a, a, None, b, a, b])
    assert [e.title for e in of(events, ScoopEvent)] == ["A", "B"]
    assert len(of(events, NoMatchEvent)) == 1
    assert of(events, SkippedEvent) == []
    assert (summary.added, summary.skipped, summary.no_match) == (2, 0, 1)
    assert isinstance(events[0], StateEvent) and events[0].state == "listening"
    assert events[-2] == summary
    assert events[-1] == StateEvent("idle", None)
    assert StateEvent("stopping", None) in events


def test_song_heard_again_after_window_is_skipped_as_duplicate():
    a = track("A")
    events, summary = run_session([a, None, None, None, None, a], dedupe_window_seconds=0.05)
    assert [e.reason for e in of(events, SkippedEvent)] == ["duplicate"]
    assert (summary.added, summary.skipped, summary.no_match) == (1, 1, 4)


def test_no_spotify_match_and_already_in_playlist_are_skipped():
    target = FakeTarget(unknown={"X"}, in_playlist={"Y"})
    events, summary = run_session([track("X"), track("Y"), track("Z")], target=target)
    assert [(e.title, e.reason) for e in of(events, SkippedEvent)] == [
        ("X", "no_spotify_match"),
        ("Y", "duplicate"),
    ]
    assert target.added == ["uri:Z"]
    assert (summary.added, summary.skipped) == (1, 2)


def test_recognition_error_is_recoverable():
    events, summary = run_session([RecognitionError("down", code="network"), track("A")])
    errors = of(events, ErrorEvent)
    assert [(e.code, e.recoverable) for e in errors] == [("network", True)]
    assert summary.added == 1


def test_spotify_error_retries_same_song_on_next_clip():
    target = FakeTarget(add_errors=[SpotifyException(500, -1, "server error")])
    a = track("A")
    events, summary = run_session([a, a], target=target)
    assert [(e.code, e.recoverable) for e in of(events, ErrorEvent)] == [("spotify_error", True)]
    assert target.added == ["uri:A"]
    assert summary.added == 1


def test_spotify_auth_error_ends_session():
    target = FakeTarget(add_errors=[SpotifyException(401, -1, "expired")])
    events, summary = run_session([track("A"), track("B")], target=target)
    assert [(e.code, e.recoverable) for e in of(events, ErrorEvent)] == [("spotify_auth", False)]
    assert summary.added == 0
    assert events[-1] == StateEvent("idle", None)


def test_mic_permission_error_ends_session():
    source = FakeSource(errors=[MicrophonePermissionError("denied")])
    events, _ = run_session([track("A")], source=source)
    assert [(e.code, e.recoverable) for e in of(events, ErrorEvent)] == [
        ("mic_permission_denied", False)
    ]
    assert source.stopped >= 1


def test_audio_error_restarts_the_stream_and_continues():
    source = FakeSource(errors=[AudioError("stalled"), None])
    events, summary = run_session([track("A")], source=source)
    assert [(e.code, e.recoverable) for e in of(events, ErrorEvent)] == [("audio_error", True)]
    assert source.started == 2
    assert summary.added == 1


def test_setup_error_reports_and_returns_to_idle():
    target = FakeTarget(prepare_error=SessionSetupError("playlist_not_modifiable", "nope"))
    events, summary = run_session([None], target=target)
    assert isinstance(events[0], ErrorEvent) and not events[0].recoverable
    assert events[1:] == [SummaryEvent(0, 0, 0, 0), StateEvent("idle", None)]


def test_stops_on_time():
    events, summary = run_session([None] * 1000, duration=0.3)
    assert summary.duration_seconds == 0
    assert 3 <= summary.no_match <= 20
    assert events[-1] == StateEvent("idle", None)


@pytest.mark.parametrize(
    ("failures", "expected"),
    [(0, 7), (1, 7), (2, 14), (3, 28), (4, 56), (5, 60), (12, 60)],
)
def test_backoff_doubles_and_caps_at_60(failures, expected):
    assert backoff_seconds(failures, 7) == expected


def test_no_time_limit_runs_until_stopped():
    events, summary = run_session([None, track("A"), None], duration=None)
    listening = [e for e in events if isinstance(e, StateEvent) and e.state == "listening"]
    assert listening and all(e.remaining_seconds is None for e in listening)
    assert (summary.added, summary.no_match) == (1, 2)
    assert events[-1] == StateEvent("idle", None)


def test_list_only_reports_each_song_once_without_spotify():
    a, b = track("A"), track("B")
    events, summary = run_session([a, a, None, b, a], list_only=True)
    assert [e.title for e in of(events, FoundEvent)] == ["A", "B"]
    assert of(events, ScoopEvent) == []
    assert (summary.found, summary.added, summary.no_match) == (2, 0, 1)
    assert events[-1] == StateEvent("idle", None)


def test_list_only_song_heard_again_after_window_is_skipped():
    a = track("A")
    events, summary = run_session(
        [a, None, None, None, None, a], list_only=True, dedupe_window_seconds=0.05
    )
    assert [e.reason for e in of(events, SkippedEvent)] == ["duplicate"]
    assert (summary.found, summary.skipped) == (1, 1)


class CountingRecognizer(ScriptedRecognizer):
    def __init__(self, script):
        super().__init__(script)
        self.calls = 0

    async def recognize(self, wav):
        self.calls += 1
        return await super().recognize(wav)


def test_silent_clip_is_reported_and_not_sent_for_recognition():
    source = FakeSource(errors=[SilentClip("quiet"), SilentClip("quiet"), None])
    events = []
    recognizer = CountingRecognizer([track("A")])
    runner = SessionRunner(
        SessionConfig(duration_seconds=5.0, playlist_id=None, source="system", **FAST),
        source=source,
        recognizer=recognizer,
        target=None,
        emit=events.append,
    )
    recognizer.runner = runner
    summary = asyncio.run(asyncio.wait_for(runner.run(), 10))
    assert len(of(events, SilenceEvent)) == 2
    assert recognizer.calls == 1
    assert not of(events, ErrorEvent)
    assert summary.found == 1 and summary.no_match == 0


def test_list_only_found_event_carries_details_for_adding_later():
    song = Track("A", "Artist", "ISRC1", "key-A", "https://img", "1019650261")
    events, _ = run_session([song], list_only=True)
    (found,) = of(events, FoundEvent)
    assert (found.isrc, found.shazam_key, found.apple_music_id) == ("ISRC1", "key-A", "1019650261")
