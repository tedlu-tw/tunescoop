"""The listening loop: capture, recognize, match, add. No UI code.

Without a playlist target the loop only lists songs: each new song is
reported with a `found` event and nothing touches Spotify.

Events (see ipc/protocol.py) go to an `emit` callback, so the same loop
serves the command line and the app.

Timing: the first clip is taken once `clip_seconds` of audio is buffered,
then a new clip every `interval_seconds` (clips overlap when the interval is
shorter than the clip). Clips are processed one at a time. If processing
runs long, the next clip is taken right after; the rolling buffer always
holds the latest audio. After a recoverable error the next clip waits
longer, doubling up to 60 seconds.
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Protocol

import requests
import spotipy
from spotipy.exceptions import SpotifyException
from spotipy.oauth2 import SpotifyOauthError

from tunescoop.audio.base import (
    AudioError,
    MicrophonePermissionError,
    SilentClip,
    StreamingAudioSource,
)
from tunescoop.ipc.protocol import (
    ErrorEvent,
    Event,
    FoundEvent,
    NoMatchEvent,
    ScoopEvent,
    SilenceEvent,
    SkippedEvent,
    SkipReason,
    StateEvent,
    SummaryEvent,
    now_iso,
)
from tunescoop.recognition.base import RecognitionError, Recognizer
from tunescoop.recognition.models import Track
from tunescoop.session.dedupe import Deduper
from tunescoop.session.log import SessionLog
from tunescoop.spotify import matcher, playlist
from tunescoop.spotify.matcher import Candidate, MatchResult
from tunescoop.spotify.playlist import AddResult

log = logging.getLogger(__name__)

MAX_BACKOFF_SECONDS = 60.0


@dataclass(frozen=True)
class SessionConfig:
    """`duration_seconds` None means no time limit: run until stopped.
    `playlist_id` None means list songs only, without Spotify. `source` is
    "mic" or "system" (what the Mac is playing)."""

    duration_seconds: float | None
    playlist_id: str | None
    source: str = "mic"
    clip_seconds: float = 10.0
    interval_seconds: float = 20.0
    dedupe_window_seconds: float = 180.0
    state_every_seconds: float = 10.0


def backoff_seconds(failures: int, interval: float) -> float:
    """Gap before the next clip after `failures` consecutive errors."""
    if failures <= 0:
        return interval
    return max(interval, min(MAX_BACKOFF_SECONDS, interval * 2 ** (failures - 1)))


class SessionSetupError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PlaylistTarget(Protocol):
    def prepare(self) -> None: ...

    def find(self, track: Track) -> MatchResult: ...

    def add(self, candidate: Candidate) -> AddResult: ...


class SpotifyTarget:
    """Matches tracks on Spotify and adds them to one playlist."""

    def __init__(self, sp: spotipy.Spotify, playlist_id: str) -> None:
        self.sp = sp
        self.playlist_id = playlist_id
        self._contents: playlist.PlaylistContents | None = None

    def prepare(self) -> None:
        mine = {p.id: p for p in playlist.list_playlists(self.sp)}
        target = mine.get(self.playlist_id)
        if target is None or not target.modifiable:
            raise SessionSetupError(
                "playlist_not_modifiable",
                "That playlist is not one you own or collaborate on.",
            )
        self._contents = playlist.load_contents(self.sp, self.playlist_id)
        log.info("Playlist %r has %d tracks", target.name, len(self._contents.uris))

    def find(self, track: Track) -> MatchResult:
        return matcher.find_track(self.sp, track)

    def add(self, candidate: Candidate) -> AddResult:
        if self._contents is None:
            raise RuntimeError("prepare() was not called")
        return playlist.add_track(self.sp, self._contents, candidate.uri, candidate.isrc)


class _Fatal(Exception):
    """Ends the session after an error event has been emitted."""


def _spotify_error(exc: Exception) -> ErrorEvent:
    if isinstance(exc, SpotifyOauthError):
        return ErrorEvent(
            "spotify_auth", "Spotify sign-in expired. Sign in again.", recoverable=False
        )
    if isinstance(exc, SpotifyException):
        if exc.http_status == 401:
            return ErrorEvent(
                "spotify_auth", "Spotify sign-in expired. Sign in again.", recoverable=False
            )
        if exc.http_status == 403:
            return ErrorEvent(
                "spotify_forbidden",
                f"Spotify refused the request: {exc.msg}",
                recoverable=False,
            )
        if exc.http_status == 404:
            return ErrorEvent(
                "playlist_not_found", "The playlist no longer exists.", recoverable=False
            )
        return ErrorEvent(
            "spotify_error", f"Spotify error {exc.http_status}: {exc.msg}", recoverable=True
        )
    return ErrorEvent("network", f"Could not reach Spotify: {exc}", recoverable=True)


class SessionRunner:
    def __init__(
        self,
        config: SessionConfig,
        source: StreamingAudioSource,
        recognizer: Recognizer,
        target: PlaylistTarget | None,
        emit: Callable[[Event], None],
        session_log: SessionLog | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.source = source
        self.recognizer = recognizer
        self.target = target
        self._emit = emit
        self._log = session_log
        self._clock = clock
        self._dedupe = Deduper(config.dedupe_window_seconds, clock)
        self._stop: asyncio.Event | None = None
        self._stop_requested = False
        self._start = 0.0
        self.added = 0
        self.skipped = 0
        self.no_match = 0
        self.found = 0

    # -- control -------------------------------------------------------------

    def request_stop(self) -> None:
        """Ask the loop to stop after the clip in progress. Safe to call any time."""
        self._stop_requested = True
        if self._stop is not None:
            self._stop.set()

    async def run(self) -> SummaryEvent:
        self._stop = asyncio.Event()
        if self._stop_requested:
            self._stop.set()
        self._start = self._clock()
        try:
            if self.target is not None:
                await asyncio.to_thread(self.target.prepare)
            await asyncio.to_thread(self.source.start)
        except SessionSetupError as exc:
            return self._finish_early(ErrorEvent(exc.code, str(exc), recoverable=False))
        except AudioError as exc:
            return self._finish_early(ErrorEvent(exc.code, str(exc), recoverable=False))
        except (SpotifyException, SpotifyOauthError, requests.RequestException) as exc:
            # The session never started, so nothing will retry.
            return self._finish_early(replace(_spotify_error(exc), recoverable=False))

        # Restart the clock so setup time does not eat into the session.
        self._start = self._clock()
        deadline = (
            math.inf
            if self.config.duration_seconds is None
            else self._start + self.config.duration_seconds
        )
        if self._log:
            self._log.start(
                playlist_id=self.config.playlist_id,
                source=self.config.source,
                duration_seconds=self.config.duration_seconds,
                clip_seconds=self.config.clip_seconds,
                interval_seconds=self.config.interval_seconds,
                dedupe_window_seconds=self.config.dedupe_window_seconds,
            )
        self._emit(StateEvent("listening", self._remaining(deadline)))
        ticker = asyncio.create_task(self._tick(deadline))
        try:
            await self._loop(deadline)
        finally:
            ticker.cancel()
            self._emit(StateEvent("stopping", None))
            await asyncio.to_thread(self.source.stop)
        return self._summarize()

    # -- internals -----------------------------------------------------------

    def _remaining(self, deadline: float) -> int | None:
        if math.isinf(deadline):
            return None
        return max(0, math.ceil(deadline - self._clock()))

    def _elapsed(self) -> float:
        return round(self._clock() - self._start, 1)

    def _finish_early(self, error: ErrorEvent) -> SummaryEvent:
        self._emit(error)
        summary = SummaryEvent(0, 0, 0, 0)
        self._emit(summary)
        self._emit(StateEvent("idle", None))
        return summary

    def _summarize(self) -> SummaryEvent:
        summary = SummaryEvent(
            added=self.added,
            skipped=self.skipped,
            no_match=self.no_match,
            duration_seconds=int(round(self._clock() - self._start)),
            found=self.found,
        )
        if self._log:
            self._log.end(
                added=summary.added,
                found=summary.found,
                skipped=summary.skipped,
                no_match=summary.no_match,
                duration_seconds=summary.duration_seconds,
            )
        self._emit(summary)
        self._emit(StateEvent("idle", None))
        return summary

    async def _tick(self, deadline: float) -> None:
        while True:
            await asyncio.sleep(self.config.state_every_seconds)
            self._emit(StateEvent("listening", self._remaining(deadline)))

    async def _wait_until(self, when: float) -> bool:
        """Sleep until `when` or a stop request. Returns True if stop was requested."""
        assert self._stop is not None
        timeout = when - self._clock()
        if timeout > 0:
            try:
                await asyncio.wait_for(self._stop.wait(), timeout)
            except asyncio.TimeoutError:
                pass
        return self._stop.is_set()

    async def _loop(self, deadline: float) -> None:
        cfg = self.config
        next_clip = self._start + cfg.clip_seconds
        failures = 0
        while True:
            stop = await self._wait_until(min(next_clip, deadline))
            if stop or self._clock() >= deadline:
                return
            clip_time = self._clock()
            try:
                ok = await self._process_clip()
            except _Fatal:
                return
            if ok:
                failures = 0
                next_clip = max(clip_time + cfg.interval_seconds, self._clock())
            else:
                failures += 1
                gap = backoff_seconds(failures, cfg.interval_seconds)
                log.info("Error %d in a row; next clip in %.0f s", failures, gap)
                next_clip = self._clock() + gap

    def _record(self, outcome: str, track: Track | None = None, **fields: Any) -> None:
        if self._log is None:
            return
        if track is not None:
            fields = {
                "title": track.title,
                "artist": track.artist,
                "isrc": track.isrc,
                "shazam_key": track.shazam_key,
                **fields,
            }
        self._log.outcome(outcome, elapsed_seconds=self._elapsed(), **fields)

    def _error(self, event: ErrorEvent, track: Track | None = None) -> None:
        self._emit(event)
        self._record("error", track, reason=f"{event.code}: {event.message}")
        if not event.recoverable:
            raise _Fatal

    async def _restart_source(self) -> None:
        try:
            await asyncio.to_thread(self.source.stop)
            await asyncio.to_thread(self.source.start)
        except AudioError as exc:
            log.warning("Could not restart the audio input: %s", exc)

    async def _process_clip(self) -> bool:
        """Handle one clip. Returns False after a recoverable error."""
        try:
            wav = self.source.latest_clip(self.config.clip_seconds)
        except SilentClip:
            # Nothing to identify; Shazam's limited requests are kept for sound.
            self._emit(SilenceEvent(now_iso()))
            self._record("silence")
            return True
        except MicrophonePermissionError as exc:
            self._error(ErrorEvent(exc.code, str(exc), recoverable=False))
            return False
        except AudioError as exc:
            self._error(ErrorEvent(exc.code, str(exc), recoverable=True))
            await self._restart_source()
            return False

        try:
            track = await self.recognizer.recognize(wav)
        except RecognitionError as exc:
            self._error(ErrorEvent(exc.code, str(exc), recoverable=True))
            return False

        if track is None:
            self.no_match += 1
            self._emit(NoMatchEvent(now_iso()))
            self._record("no_match")
            return True

        key = track.shazam_key
        if self._dedupe.is_repeat(key):
            self._dedupe.mark_seen(key)
            self._record("repeat", track)
            return True
        if self._dedupe.was_added(key):
            self._dedupe.mark_seen(key)
            earlier = "added" if self.target is not None else "found"
            self._skip(track, "duplicate", f"{earlier} earlier this session")
            return True

        if self.target is None:
            self._dedupe.mark_added(key)
            self.found += 1
            self._emit(
                FoundEvent(
                    track.title,
                    track.artist,
                    track.cover_url,
                    now_iso(),
                    isrc=track.isrc,
                    shazam_key=track.shazam_key,
                    apple_music_id=track.apple_music_id,
                )
            )
            self._record("found", track)
            return True

        try:
            result = await asyncio.to_thread(self.target.find, track)
            if not result.matched:
                self._dedupe.mark_seen(key)
                self._skip(track, "no_spotify_match", result.reason)
                return True
            cand = result.candidate
            assert cand is not None
            added = await asyncio.to_thread(self.target.add, cand)
        except (SpotifyException, SpotifyOauthError, requests.RequestException) as exc:
            # Not marked as seen, so the next clip of this song tries again.
            self._error(_spotify_error(exc), track)
            return False

        if not added.added:
            self._dedupe.mark_seen(key)
            self._skip(track, "duplicate", added.reason, spotify_uri=cand.uri)
            return True

        self._dedupe.mark_added(key)
        self.added += 1
        self._emit(ScoopEvent(track.title, track.artist, track.cover_url, cand.uri, now_iso()))
        self._record("added", track, spotify_uri=cand.uri, reason=result.reason)
        return True

    def _skip(self, track: Track, reason: SkipReason, detail: str, **fields: Any) -> None:
        self.skipped += 1
        self._emit(SkippedEvent(track.title, track.artist, reason))
        self._record(f"skipped_{reason}", track, reason=detail, **fields)
