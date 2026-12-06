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
