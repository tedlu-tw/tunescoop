"""Reading and changing the user's Spotify playlists."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import spotipy

PAGE_SIZE = 50


@dataclass(frozen=True)
class PlaylistInfo:
    id: str
    name: str
    track_count: int | None
    owned: bool
    collaborative: bool

    @property
    def modifiable(self) -> bool:
        return self.owned or self.collaborative


def _track_count(item: dict[str, Any]) -> int | None:
    # Spotify renamed the playlist "tracks" object to "items" in February 2026.
    # Apps created after that get "items"; older apps may still get "tracks".
    # Spotify's migration guide says the object can be absent for playlists the
    # user neither owns nor collaborates on; observed in December 2026, it was
    # still returned with a total for those playlists.
    for key in ("items", "tracks"):
        ref = item.get(key)
        if isinstance(ref, dict) and isinstance(ref.get("total"), int):
            return ref["total"]
    return None


def parse_playlist(item: dict[str, Any], user_id: str) -> PlaylistInfo:
    owner = item.get("owner") or {}
    return PlaylistInfo(
        id=str(item["id"]),
        name=str(item.get("name") or ""),
        track_count=_track_count(item),
        owned=owner.get("id") == user_id,
        collaborative=bool(item.get("collaborative")),
    )


def list_playlists(sp: spotipy.Spotify) -> list[PlaylistInfo]:
    """Return every playlist in the current user's library, in Spotify's order."""
    user_id = str(sp.me()["id"])
    result: list[PlaylistInfo] = []
    page: dict[str, Any] | None = sp.current_user_playlists(limit=PAGE_SIZE)
    while page:
        for item in page.get("items") or []:
            if item:  # Spotify sometimes returns null entries
                result.append(parse_playlist(item, user_id))
        page = sp.next(page) if page.get("next") else None
    return result


@dataclass
class PlaylistContents:
    """URIs and ISRCs already in a playlist, for duplicate checks."""

    playlist_id: str
    uris: set[str]
    isrcs: set[str]

    def duplicate_reason(self, uri: str, isrc: str | None) -> str | None:
        if uri in self.uris:
            return "already in playlist"
        if isrc and isrc.upper() in self.isrcs:
            return "same recording already in playlist (ISRC)"
        return None

    def remember(self, uri: str, isrc: str | None) -> None:
        self.uris.add(uri)
        if isrc:
            self.isrcs.add(isrc.upper())


def _entry_track(entry: dict[str, Any]) -> dict[str, Any] | None:
    # Since February 2026 each playlist entry holds the track under "item";
    # before, it was "track".
    for key in ("item", "track"):
        value = entry.get(key)
        if isinstance(value, dict):
            return value
    return None


def load_contents(sp: spotipy.Spotify, playlist_id: str) -> PlaylistContents:
    """Read every entry of a playlist the user owns or collaborates on."""
    contents = PlaylistContents(playlist_id=playlist_id, uris=set(), isrcs=set())
    page: dict[str, Any] | None = sp.playlist_items(playlist_id, limit=PAGE_SIZE)
    while page:
        for entry in page.get("items") or []:
            track = _entry_track(entry or {})
            if not track or not track.get("uri"):
                continue
            contents.remember(str(track["uri"]), (track.get("external_ids") or {}).get("isrc"))
        page = sp.next(page) if page.get("next") else None
    return contents


@dataclass(frozen=True)
class AddResult:
    added: bool
    reason: str


def add_track(
    sp: spotipy.Spotify,
    contents: PlaylistContents,
    uri: str,
    isrc: str | None = None,
) -> AddResult:
    """Add `uri` to the playlist unless it, or the same ISRC, is already there.

    `contents` is updated after a successful add, so callers can keep one
    PlaylistContents for a whole session instead of re-reading the playlist.
    """
    duplicate = contents.duplicate_reason(uri, isrc)
    if duplicate:
        return AddResult(added=False, reason=duplicate)
    sp.playlist_add_items(contents.playlist_id, [uri])
    contents.remember(uri, isrc)
    return AddResult(added=True, reason="added")
