"""JSON-lines server on stdin/stdout: `python -m tunescoop serve`.

The app starts this as a subprocess. Commands arrive one per line on stdin;
events leave one per line on stdout. Stdout carries protocol messages and
nothing else: logs go to stderr. When stdin closes (the app quit or
crashed), the server stops any session and exits.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import threading
from collections.abc import Callable
from typing import TextIO

import requests
import spotipy
from spotipy.exceptions import SpotifyException
from spotipy.oauth2 import SpotifyOauthError

from tunescoop import config
from tunescoop.audio.streams import make_stream
from tunescoop.ipc.protocol import (
    AddDoneEvent,
    AddResultEvent,
    AddTracksCommand,
    AuthEvent,
    AuthStatusCommand,
    CancelSignInCommand,
    Command,
    ErrorEvent,
    Event,
    ListPlaylistsCommand,
    PlaylistItem,
    PlaylistsEvent,
    ProtocolError,
    SignInCommand,
    SignOutCommand,
    StartCommand,
    StateEvent,
    StopCommand,
    encode_event,
    parse_command,
)
from tunescoop.recognition.models import Track
from tunescoop.recognition.shazamio_impl import ShazamioRecognizer
from tunescoop.session.log import SessionLog
from tunescoop.session.runner import (
    SessionConfig,
    SessionRunner,
    SessionSetupError,
    SpotifyTarget,
)
from tunescoop.spotify import auth, playlist

log = logging.getLogger(__name__)

SHUTDOWN_GRACE_SECONDS = 30.0
SPOTIFY_ERRORS = (SpotifyException, SpotifyOauthError, requests.RequestException)


def _default_session_factory(
    cfg: SessionConfig, sp: spotipy.Spotify | None, emit: Callable[[Event], None]
) -> tuple[SessionRunner, Callable[[], object]]:
    """Build a real session. Returns the runner and an async cleanup callable.

    Without a playlist (list only), `sp` is None and Spotify is not used.
    """
    recognizer = ShazamioRecognizer()
    session_log = SessionLog()
    runner = SessionRunner(
        cfg,
        source=make_stream(cfg.source),
        recognizer=recognizer,
        target=(SpotifyTarget(sp, cfg.playlist_id) if sp is not None and cfg.playlist_id else None),
        emit=emit,
        session_log=session_log,
    )

    async def cleanup() -> None:
        await recognizer.close()
        session_log.close()

    return runner, cleanup


class EngineServer:
    def __init__(
        self,
        out: TextIO,
        session_factory: Callable[..., tuple[SessionRunner, Callable[[], object]]] = (
            _default_session_factory
        ),
    ) -> None:
        self._out = out
        self._write_lock = threading.Lock()
        self._session_factory = session_factory
        self._runner: SessionRunner | None = None
        self._session_task: asyncio.Task[None] | None = None
        self._sign_in_task: asyncio.Task[None] | None = None
        self._add_task: asyncio.Task[None] | None = None
        self._sign_in_cancel = threading.Event()
        self._out_closed = False

    # -- output --------------------------------------------------------------

    def emit(self, event: Event) -> None:
        if self._out_closed:
            return
        line = encode_event(event) + "\n"
        with self._write_lock:
            try:
                self._out.write(line)
                self._out.flush()
            except (BrokenPipeError, ValueError):
                # The app is gone; keep shutting down quietly.
                self._out_closed = True

    def _error(self, code: str, message: str, recoverable: bool) -> None:
        self.emit(ErrorEvent(code, message, recoverable))

    def _spotify_failure(self, exc: Exception) -> None:
        if isinstance(exc, SpotifyOauthError) or (
            isinstance(exc, SpotifyException) and exc.http_status == 401
        ):
            self._error("spotify_auth", "Spotify sign-in expired. Sign in again.", False)
            self.emit(AuthEvent(False, None))
        elif isinstance(exc, SpotifyException):
            self._error("spotify_error", f"Spotify error {exc.http_status}: {exc.msg}", True)
        else:
            self._error("network", "Could not reach Spotify.", True)

    # -- main loop -----------------------------------------------------------

    @property
    def session_running(self) -> bool:
        return self._session_task is not None and not self._session_task.done()

    @property
    def adding(self) -> bool:
        return self._add_task is not None and not self._add_task.done()

    async def serve(self, lines: asyncio.Queue[str | None]) -> None:
        """Handle commands from `lines` until it yields None (stdin closed)."""
        self.emit(StateEvent("idle", None))
        while True:
            line = await lines.get()
            if line is None:
                break
            line = line.strip()
            if not line:
                continue
            try:
                command = parse_command(line)
            except ProtocolError as exc:
                self._error("bad_command", str(exc), True)
                continue
            log.debug("Command: %s", command)
            await self.handle(command)
        await self.shutdown()

    async def handle(self, command: Command) -> None:
        if isinstance(command, AuthStatusCommand):
            await self._auth_status()
        elif isinstance(command, SignInCommand):
            self._start_sign_in()
        elif isinstance(command, CancelSignInCommand):
            self._sign_in_cancel.set()
        elif isinstance(command, SignOutCommand):
            await self._sign_out()
        elif isinstance(command, ListPlaylistsCommand):
            await self._list_playlists()
        elif isinstance(command, StartCommand):
            await self._start_session(command)
        elif isinstance(command, AddTracksCommand):
            self._start_adding(command)
        elif isinstance(command, StopCommand):
            if self._runner is not None and self.session_running:
                self._runner.request_stop()
            else:
                self.emit(StateEvent("idle", None))

    async def shutdown(self) -> None:
        self._sign_in_cancel.set()
        if self._runner is not None:
            self._runner.request_stop()
        tasks = [
            t
            for t in (self._session_task, self._sign_in_task, self._add_task)
            if t and not t.done()
        ]
        if tasks:
            _done, pending = await asyncio.wait(tasks, timeout=SHUTDOWN_GRACE_SECONDS)
            for task in pending:
                task.cancel()

    # -- commands ------------------------------------------------------------

    async def _client(self) -> spotipy.Spotify | None:
        """Cached-token client, or None after emitting the reason."""
        try:
            return await asyncio.to_thread(auth.get_client)
        except auth.NotSignedInError:
            self.emit(AuthEvent(False, None))
            return None
        except config.ConfigError as exc:
            self._error("config", str(exc), False)
            return None

    async def _auth_status(self) -> None:
        try:
            config.spotify_settings()
        except config.ConfigError as exc:
            self._error("config", str(exc), False)
            self.emit(AuthEvent(False, None))
            return
        sp = await self._client()
        if sp is None:
            return
        try:
            name = await asyncio.to_thread(auth.display_name, sp)
        except SpotifyOauthError:
            self.emit(AuthEvent(False, None))
            return
        except SPOTIFY_ERRORS as exc:
            # Offline: a cached token means signed in, name unknown for now.
            log.warning("Could not fetch the Spotify profile: %s", exc)
            self.emit(AuthEvent(True, None))
            return
        self.emit(AuthEvent(True, name))

    def _start_sign_in(self) -> None:
        if self._sign_in_task is not None and not self._sign_in_task.done():
            log.info("Sign-in already in progress")
            return
        self._sign_in_cancel.clear()
        self._sign_in_task = asyncio.create_task(self._sign_in())

    async def _sign_in(self) -> None:
        try:
            sp = await asyncio.to_thread(auth.sign_in, None, self._sign_in_cancel)
            name = await asyncio.to_thread(auth.display_name, sp)
        except auth.SignInCancelledError:
            self.emit(AuthEvent(False, None))
            return
        except auth.SignInError as exc:
            self._error("sign_in_failed", str(exc), True)
            self.emit(AuthEvent(False, None))
            return
        except config.ConfigError as exc:
            self._error("config", str(exc), False)
            self.emit(AuthEvent(False, None))
            return
        except SPOTIFY_ERRORS as exc:
            self._spotify_failure(exc)
            self.emit(AuthEvent(False, None))
            return
        self.emit(AuthEvent(True, name))

    async def _sign_out(self) -> None:
        self._sign_in_cancel.set()
        if self._runner is not None and self.session_running:
            self._runner.request_stop()
            assert self._session_task is not None
            await asyncio.wait([self._session_task], timeout=SHUTDOWN_GRACE_SECONDS)
        auth.sign_out()
        self.emit(AuthEvent(False, None))

    async def _list_playlists(self) -> None:
        sp = await self._client()
        if sp is None:
            return
        try:
            items = await asyncio.to_thread(playlist.list_playlists, sp)
        except SPOTIFY_ERRORS as exc:
            self._spotify_failure(exc)
            return
        # Only playlists Tunescoop can add to.
        self.emit(
            PlaylistsEvent(
                items=[
                    PlaylistItem(p.id, p.name, p.track_count, p.owned)
                    for p in items
                    if p.modifiable
                ]
            )
        )

    async def _start_session(self, command: StartCommand) -> None:
        if self.session_running:
            self._error("already_running", "A session is already running.", True)
            return
        if self.adding:
            self._error("busy", "Songs are still being added to a playlist.", True)
            return
        sp: spotipy.Spotify | None = None
        if command.playlist_id is not None:
            sp = await self._client()
            if sp is None:
                self._error("not_signed_in", "Sign in to Spotify first.", False)
                return
        defaults = config.SessionSettings()
        cfg = SessionConfig(
            duration_seconds=command.duration_seconds,
            playlist_id=command.playlist_id,
            source=command.source,
            clip_seconds=defaults.clip_seconds,
            interval_seconds=defaults.interval_seconds,
            dedupe_window_seconds=defaults.dedupe_window_seconds,
        )
        runner, cleanup = self._session_factory(cfg, sp, self.emit)
        self._runner = runner
        self._session_task = asyncio.create_task(self._run_session(runner, cleanup))

    # -- adding a list later --------------------------------------------------

    def _start_adding(self, command: AddTracksCommand) -> None:
        if self.session_running or self.adding:
            self._error("busy", "Wait for the session or the songs being added to finish.", True)
            return
        self._add_task = asyncio.create_task(self._add_tracks(command))

    async def _add_tracks(self, command: AddTracksCommand) -> None:
        """Match each song on Spotify and add it, reporting one result per song."""
        total = len(command.tracks)
        sp = await self._client()
        if sp is None:
            self._error("not_signed_in", "Sign in to Spotify first.", False)
            self.emit(AddDoneEvent(0, 0, total))
            return
        target = SpotifyTarget(sp, command.playlist_id)
        try:
            await asyncio.to_thread(target.prepare)
        except SessionSetupError as exc:
            self._error(exc.code, str(exc), True)
            self.emit(AddDoneEvent(0, 0, total))
            return
        except SPOTIFY_ERRORS as exc:
            self._spotify_failure(exc)
            self.emit(AddDoneEvent(0, 0, total))
            return

        added = skipped = failed = 0
        for index, ref in enumerate(command.tracks):
            track = Track(ref.title, ref.artist, ref.isrc, ref.shazam_key, None, ref.apple_music_id)
            try:
                match = await asyncio.to_thread(target.find, track)
                if match.candidate is None:
                    skipped += 1
                    self.emit(
                        AddResultEvent(ref.shazam_key, "no_spotify_match", None, match.reason)
                    )
                    continue
                result = await asyncio.to_thread(target.add, match.candidate)
            except SPOTIFY_ERRORS as exc:
                if _is_auth_failure(exc):
                    # Every later song would fail the same way.
                    self._spotify_failure(exc)
                    failed += total - index
                    break
                failed += 1
                self.emit(AddResultEvent(ref.shazam_key, "error", None, str(exc)))
                continue
            if result.added:
                added += 1
                self.emit(
                    AddResultEvent(ref.shazam_key, "added", match.candidate.uri, match.reason)
                )
            else:
                skipped += 1
                self.emit(
                    AddResultEvent(ref.shazam_key, "duplicate", match.candidate.uri, result.reason)
                )
        self.emit(AddDoneEvent(added, skipped, failed))

    async def _run_session(self, runner: SessionRunner, cleanup: Callable[[], object]) -> None:
        try:
            await runner.run()
        except Exception:
            log.exception("Session failed")
            self._error("internal", "The session stopped because of an unexpected error.", False)
            self.emit(StateEvent("idle", None))
        finally:
            result = cleanup()
            if asyncio.iscoroutine(result):
                await result


def _is_auth_failure(exc: Exception) -> bool:
    return isinstance(exc, SpotifyOauthError) or (
        isinstance(exc, SpotifyException) and exc.http_status == 401
    )


def _stdin_lines(loop: asyncio.AbstractEventLoop, queue: asyncio.Queue[str | None]) -> None:
    """Read stdin on a thread; put each line on the queue, then None at EOF."""
    try:
        for line in sys.stdin:
            loop.call_soon_threadsafe(queue.put_nowait, line)
    finally:
        loop.call_soon_threadsafe(queue.put_nowait, None)


def take_over_stdout() -> TextIO:
    """Return a private stream for protocol output and point fd 1 at stderr.

    After this, a stray print() or C-level write to stdout lands in stderr
    instead of corrupting the protocol stream.
    """
    sys.stdout.flush()
    proto_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(proto_fd, "w", encoding="utf-8", buffering=1)


async def serve_stdio() -> int:
    out = take_over_stdout()
    server = EngineServer(out)
    loop = asyncio.get_running_loop()
    lines: asyncio.Queue[str | None] = asyncio.Queue()
    threading.Thread(target=_stdin_lines, args=(loop, lines), daemon=True).start()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lines.put_nowait, None)
    await server.serve(lines)
    try:
        out.close()
    except BrokenPipeError:
        pass
    return 0
