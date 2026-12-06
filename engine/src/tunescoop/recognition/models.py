"""Data types shared by recognizers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Track:
    """A song identified from audio."""

    title: str
    artist: str
    isrc: str | None
    shazam_key: str
    cover_url: str | None
