"""Messages between the engine and the app (newline-delimited JSON).

Each message is one JSON object with a "type". This module holds the events
the engine emits. Commands from the app are added with the IPC server (M5).
"""

from __future__ import annotations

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
class ErrorEvent:
    type: ClassVar[str] = "error"
    code: str
    message: str
    recoverable: bool


@dataclass(frozen=True)
class SummaryEvent:
    type: ClassVar[str] = "summary"
    added: int
    skipped: int
    no_match: int
    duration_seconds: int


Event = (
    AuthEvent
    | PlaylistsEvent
    | StateEvent
    | ScoopEvent
    | SkippedEvent
    | NoMatchEvent
    | ErrorEvent
    | SummaryEvent
)


def event_to_dict(event: Event) -> dict[str, Any]:
    return {"type": event.type, **asdict(event)}
