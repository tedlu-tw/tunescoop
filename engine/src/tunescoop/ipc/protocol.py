"""Messages between the engine and the app (newline-delimited JSON).

Each message is one JSON object with a "type". Commands go from the app to
the engine on stdin; events go from the engine to the app on stdout.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, ClassVar, Literal

SessionState = Literal["idle", "listening", "stopping"]
SkipReason = Literal["duplicate", "no_spotify_match"]


def now_iso() -> str:
    """Local time with UTC offset, to the second, e.g. 2026-12-06T21:32:05+08:00."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass(frozen=True)
class AuthEvent:
    type: ClassVar[str] = "auth"
    signed_in: bool
    display_name: str | None


@dataclass(frozen=True)
class PlaylistItem:
    id: str
    name: str
    track_count: int | None
    owned: bool


@dataclass(frozen=True)
class PlaylistsEvent:
    type: ClassVar[str] = "playlists"
    items: list[PlaylistItem]


@dataclass(frozen=True)
class StateEvent:
    type: ClassVar[str] = "state"
    state: SessionState
    remaining_seconds: int | None


@dataclass(frozen=True)
class ScoopEvent:
    type: ClassVar[str] = "scoop"
    title: str
    artist: str
    cover_url: str | None
    spotify_uri: str
    at: str


@dataclass(frozen=True)
class FoundEvent:
    """A song identified in a session without a playlist (list only).
    `isrc`, `shazam_key` and `apple_music_id` let the app send it back in
    `add_tracks` to add it to a playlist later."""

    type: ClassVar[str] = "found"
    title: str
    artist: str
    cover_url: str | None
    at: str
    isrc: str | None = None
    shazam_key: str | None = None
    apple_music_id: str | None = None


@dataclass(frozen=True)
class SkippedEvent:
    type: ClassVar[str] = "skipped"
    title: str
    artist: str
    reason: SkipReason


@dataclass(frozen=True)
class NoMatchEvent:
    type: ClassVar[str] = "no_match"
    at: str


@dataclass(frozen=True)
class SilenceEvent:
    """A clip of the Mac's audio was silent, so it was not sent to Shazam."""

    type: ClassVar[str] = "silence"
    at: str


@dataclass(frozen=True)
class ErrorEvent:
    type: ClassVar[str] = "error"
    code: str
    message: str
    recoverable: bool


@dataclass(frozen=True)
class SummaryEvent:
    """`found` counts songs listed in a session without a playlist."""

    type: ClassVar[str] = "summary"
    added: int
    skipped: int
    no_match: int
    duration_seconds: int
    found: int = 0


AddOutcome = Literal["added", "duplicate", "no_spotify_match", "error"]


@dataclass(frozen=True)
class AddResultEvent:
    """One song from `add_tracks`. `detail` explains a skip or an error."""

    type: ClassVar[str] = "add_result"
    shazam_key: str
    outcome: AddOutcome
    spotify_uri: str | None
    detail: str


@dataclass(frozen=True)
class AddDoneEvent:
    """`add_tracks` finished. `skipped` counts duplicates and songs not on
    Spotify; `failed` counts errors and songs not tried."""

    type: ClassVar[str] = "add_done"
    added: int
    skipped: int
    failed: int


Event = (
    AuthEvent
    | PlaylistsEvent
    | StateEvent
    | ScoopEvent
    | FoundEvent
    | SkippedEvent
    | NoMatchEvent
    | SilenceEvent
    | ErrorEvent
    | SummaryEvent
    | AddResultEvent
    | AddDoneEvent
)


def event_to_dict(event: Event) -> dict[str, Any]:
    return {"type": event.type, **asdict(event)}


def encode_event(event: Event) -> str:
    """One JSON line, without the trailing newline."""
    return json.dumps(event_to_dict(event), ensure_ascii=False, separators=(",", ":"))


# -- commands ---------------------------------------------------------------


class ProtocolError(ValueError):
    """A command line could not be parsed."""


@dataclass(frozen=True)
class AuthStatusCommand:
    type: ClassVar[str] = "auth_status"


@dataclass(frozen=True)
class SignInCommand:
    """Open the browser to sign in. Not in the original protocol table; the
    app needs it for its sign-in button."""

    type: ClassVar[str] = "sign_in"


@dataclass(frozen=True)
class CancelSignInCommand:
    type: ClassVar[str] = "cancel_sign_in"


@dataclass(frozen=True)
class SignOutCommand:
    type: ClassVar[str] = "sign_out"


@dataclass(frozen=True)
class ListPlaylistsCommand:
    type: ClassVar[str] = "list_playlists"


@dataclass(frozen=True)
class StartCommand:
    """`duration_seconds` null means no time limit (run until `stop`).
    `playlist_id` null means list the songs without Spotify. `source` is
    "mic" for the microphone or "system" for what the Mac is playing."""

    type: ClassVar[str] = "start"
    duration_seconds: int | None
    playlist_id: str | None
    source: Literal["mic", "system"] = "mic"


@dataclass(frozen=True)
class TrackRef:
    """A song to add, as the `found` event described it."""

    title: str
    artist: str
    shazam_key: str
    isrc: str | None = None
    apple_music_id: str | None = None


@dataclass(frozen=True)
class AddTracksCommand:
    """Match each song on Spotify and add it to the playlist."""

    type: ClassVar[str] = "add_tracks"
    playlist_id: str
    tracks: tuple[TrackRef, ...]


MAX_ADD_TRACKS = 500


@dataclass(frozen=True)
class StopCommand:
    type: ClassVar[str] = "stop"


Command = (
    AuthStatusCommand
    | SignInCommand
    | CancelSignInCommand
    | SignOutCommand
    | ListPlaylistsCommand
    | StartCommand
    | AddTracksCommand
    | StopCommand
)

_SIMPLE_COMMANDS: dict[str, Command] = {
    c.type: c
    for c in (
        AuthStatusCommand(),
        SignInCommand(),
        CancelSignInCommand(),
        SignOutCommand(),
        ListPlaylistsCommand(),
        StopCommand(),
    )
}


def parse_command(line: str) -> Command:
    try:
        data = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"Not valid JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ProtocolError("A command must be a JSON object.")
    kind = data.get("type")
    if kind in _SIMPLE_COMMANDS:
        return _SIMPLE_COMMANDS[kind]
    if kind == StartCommand.type:
        # The key must be present: null means no time limit, so a missing
        # field must not silently start an endless session.
        if "duration_seconds" not in data:
            raise ProtocolError("start needs duration_seconds (an integer, or null for no limit).")
        # Same for playlist_id: null means list only, not "forgot to send".
        if "playlist_id" not in data:
            raise ProtocolError("start needs playlist_id (a string, or null to list only).")
        duration = data["duration_seconds"]
        playlist_id = data["playlist_id"]
        source = data.get("source", "mic")
        if duration is not None and (
            not isinstance(duration, int) or isinstance(duration, bool) or duration <= 0
        ):
            raise ProtocolError("start needs a positive integer duration_seconds, or null.")
        if playlist_id is not None and (not isinstance(playlist_id, str) or not playlist_id):
            raise ProtocolError("start needs a playlist_id string, or null.")
        if source not in ("mic", "system"):
            raise ProtocolError(f"Unsupported source {source!r}; use 'mic' or 'system'.")
        return StartCommand(duration_seconds=duration, playlist_id=playlist_id, source=source)
    if kind == AddTracksCommand.type:
        return _parse_add_tracks(data)
    raise ProtocolError(f"Unknown command type {kind!r}.")


def _parse_add_tracks(data: dict[str, Any]) -> AddTracksCommand:
    playlist_id = data.get("playlist_id")
    if not isinstance(playlist_id, str) or not playlist_id:
        raise ProtocolError("add_tracks needs a playlist_id string.")
    tracks = data.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        raise ProtocolError("add_tracks needs a non-empty tracks list.")
    if len(tracks) > MAX_ADD_TRACKS:
        raise ProtocolError(f"add_tracks takes at most {MAX_ADD_TRACKS} tracks.")
    refs = []
    for item in tracks:
        if not isinstance(item, dict):
            raise ProtocolError("Each track must be a JSON object.")
        fields = {k: item.get(k) for k in ("title", "artist", "shazam_key")}
        if not all(isinstance(v, str) and v for v in fields.values()):
            raise ProtocolError("Each track needs title, artist and shazam_key strings.")
        optional = {k: item.get(k) for k in ("isrc", "apple_music_id")}
        if not all(v is None or isinstance(v, str) for v in optional.values()):
            raise ProtocolError("isrc and apple_music_id must be strings or null.")
        refs.append(TrackRef(**fields, **optional))
    return AddTracksCommand(playlist_id=playlist_id, tracks=tuple(refs))


def encode_command(command: Command) -> str:
    return json.dumps({"type": command.type, **asdict(command)}, separators=(",", ":"))
