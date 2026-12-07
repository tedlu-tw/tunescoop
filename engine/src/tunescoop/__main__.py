"""Command line entry point: python -m tunescoop <command>."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
import time

from tunescoop import config
from tunescoop.audio.streams import SOURCES, make_stream
from tunescoop.ipc.protocol import (
    ErrorEvent,
    Event,
    FoundEvent,
    NoMatchEvent,
    ScoopEvent,
    SilenceEvent,
    SkippedEvent,
    StateEvent,
    SummaryEvent,
)
from tunescoop.recognition.shazamio_impl import ShazamioRecognizer
from tunescoop.session.log import SessionLog
from tunescoop.session.runner import SessionConfig, SessionRunner, SpotifyTarget
from tunescoop.spotify import auth, playlist


def _cmd_auth(args: argparse.Namespace) -> int:
    if args.sign_out:
        auth.sign_out()
        print("Signed out. Removed the cached Spotify token.")
        return 0
    sp = auth.sign_in()
    print(f"Signed in to Spotify as {auth.display_name(sp)}.")
    print(f"Token cache: {config.TOKEN_CACHE_PATH}")
    return 0


def _cmd_playlists(args: argparse.Namespace) -> int:
    sp = auth.get_client()
    items = playlist.list_playlists(sp)
    if args.modifiable:
        items = [p for p in items if p.modifiable]
    if not items:
        print("No playlists found.")
        return 0
    for p in items:
        count = "?" if p.track_count is None else str(p.track_count)
        flags = ", ".join(
            flag for flag, on in (("owned", p.owned), ("collaborative", p.collaborative)) if on
        )
        print(f"{p.id}  {count:>5}  {p.name}" + (f"  ({flags})" if flags else ""))
    return 0


def _clock_text(seconds: int) -> str:
    h, rest = divmod(max(0, seconds), 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class _ConsolePrinter:
    """Prints session events as readable lines on stdout."""

    def __init__(self) -> None:
        self._last_minute: int | None = None
        self._said_unlimited = False

    def __call__(self, event: Event) -> None:
        stamp = time.strftime("%H:%M:%S")
        if isinstance(event, StateEvent):
            if event.state == "listening" and event.remaining_seconds is None:
                if not self._said_unlimited:
                    self._said_unlimited = True
                    print(f"[{stamp}] listening, no time limit (Ctrl-C to stop)")
            elif event.state == "listening" and event.remaining_seconds is not None:
                minute = event.remaining_seconds // 60
                if minute != self._last_minute:
                    self._last_minute = minute
                    print(f"[{stamp}] listening, {_clock_text(event.remaining_seconds)} left")
            elif event.state == "stopping":
                print(f"[{stamp}] stopping")
        elif isinstance(event, ScoopEvent):
            print(f"[{stamp}] added      {event.title} - {event.artist}")
        elif isinstance(event, FoundEvent):
            print(f"[{stamp}] found      {event.title} - {event.artist}")
        elif isinstance(event, SkippedEvent):
            reason = event.reason.replace("_", " ")
            print(f"[{stamp}] skipped    {event.title} - {event.artist} ({reason})")
        elif isinstance(event, NoMatchEvent):
            print(f"[{stamp}] no match")
        elif isinstance(event, SilenceEvent):
            print(f"[{stamp}] silence")
        elif isinstance(event, ErrorEvent):
            tail = "will retry" if event.recoverable else "stopping"
            print(f"[{stamp}] error      {event.code}: {event.message} ({tail})")
        elif isinstance(event, SummaryEvent):
            first = f"Found {event.found}" if event.found else f"Added {event.added}"
            print(
                f"{first} · Skipped {event.skipped} · No match {event.no_match}"
                f" · {_clock_text(event.duration_seconds)}"
            )
        sys.stdout.flush()


async def _run_session(cfg: SessionConfig) -> int:
    sp = auth.get_client() if cfg.playlist_id else None
    session_log = SessionLog()
    recognizer = ShazamioRecognizer()
    runner = SessionRunner(
        cfg,
        source=make_stream(cfg.source),
        recognizer=recognizer,
        target=SpotifyTarget(sp, cfg.playlist_id) if sp and cfg.playlist_id else None,
        emit=_ConsolePrinter(),
        session_log=session_log,
    )
    loop = asyncio.get_running_loop()

    def on_signal() -> None:
        print("Stopping after the current clip. Press Ctrl-C again to quit now.")
        runner.request_stop()
        # A second Ctrl-C gets Python's default handling (KeyboardInterrupt).
        loop.remove_signal_handler(signal.SIGINT)

    loop.add_signal_handler(signal.SIGINT, on_signal)
    loop.add_signal_handler(signal.SIGTERM, runner.request_stop)
    try:
        await runner.run()
    finally:
        await recognizer.close()
        session_log.close()
    print(f"Log: {session_log.csv_path}")
    print(f"     {session_log.jsonl_path}")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    from tunescoop.ipc.server import serve_stdio

    return asyncio.run(serve_stdio())


def _cmd_run(args: argparse.Namespace) -> int:
    defaults = config.SessionSettings()
    cfg = SessionConfig(
        duration_seconds=None if args.minutes is None else args.minutes * 60,
        playlist_id=args.playlist,
        source=args.source,
        clip_seconds=args.clip_seconds or defaults.clip_seconds,
        interval_seconds=args.interval_seconds or defaults.interval_seconds,
        dedupe_window_seconds=args.dedupe_window or defaults.dedupe_window_seconds,
    )
    return asyncio.run(_run_session(cfg))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tunescoop")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging to stderr")
    sub = parser.add_subparsers(dest="command", required=True)

    p_auth = sub.add_parser("auth", help="sign in to Spotify (opens the browser)")
    p_auth.add_argument("--sign-out", action="store_true", help="delete the cached token")
    p_auth.set_defaults(func=_cmd_auth)

    p_pl = sub.add_parser("playlists", help="list your Spotify playlists")
    p_pl.add_argument(
        "--modifiable", action="store_true", help="only playlists you own or collaborate on"
    )
    p_pl.set_defaults(func=_cmd_playlists)

    p_run = sub.add_parser(
        "run", help="listen and add songs to a playlist, or only list them without --playlist"
    )
    p_run.add_argument("--minutes", type=float, help="how long to listen (default: until Ctrl-C)")
    p_run.add_argument(
        "--playlist", help="playlist ID (see `playlists`); leave out to list songs without Spotify"
    )
    p_run.add_argument(
        "--source",
        choices=SOURCES,
        default="mic",
        help="mic: the microphone (default); system: what the Mac is playing (macOS 14.2+)",
    )
    p_run.add_argument("--clip-seconds", type=float, help="length of each clip (default 10)")
    p_run.add_argument(
        "--interval-seconds", type=float, help="time between clip starts (default 20)"
    )
    p_run.add_argument(
        "--dedupe-window", type=float, help="seconds to ignore a repeated song (default 180)"
    )
    p_run.set_defaults(func=_cmd_run)

    p_serve = sub.add_parser(
        "serve", help="JSON-lines server on stdin/stdout, used by the menu bar app"
    )
    p_serve.set_defaults(func=_cmd_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    for noisy in ("spotipy", "urllib3", "aiohttp", "aiohttp_retry", "shazamio", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        return int(args.func(args))
    except (config.ConfigError, auth.NotSignedInError, auth.SignInError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
