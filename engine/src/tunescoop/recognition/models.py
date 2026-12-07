"""Data types shared by recognizers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Track:
    """A song identified from audio. `apple_music_id` is the Apple Music
    track ID Shazam gives, used to look up the song's length."""

    title: str
    artist: str
    isrc: str | None
    shazam_key: str
    cover_url: str | None
    apple_music_id: str | None = None
