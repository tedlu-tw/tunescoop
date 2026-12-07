"""Song details from Apple's public iTunes lookup service.

Shazam gives each song's Apple Music track ID but not its length, and only
one spelling of its title and artist. Apple's lookup returns the length,
and each country's store spells the names in its own way: the US store in
Latin letters, the Japanese and Korean stores often in the original script
(for example "A Little Happiness" by Hebe Tien in the US, 小幸運 by 田馥甄
in Japan). The matcher uses this only when a song is not found on Spotify
under Shazam's names. The request sends the track ID and nothing else.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

import requests

log = logging.getLogger(__name__)

LOOKUP_URL = "https://itunes.apple.com/lookup"
# Stores tried, in order. A track ID is missing from some stores (for
# example Taiwan's, for a Taiwanese song), so several are asked.
STOREFRONTS = ("us", "jp", "kr")
TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True)
class AppleTrack:
    title: str
    artist: str
    duration_ms: int


def lookup(
    apple_id: str,
    storefronts: tuple[str, ...] = STOREFRONTS,
    get: Callable[..., requests.Response] = requests.get,
) -> list[AppleTrack]:
    """The track as each store names it, without repeats. Empty on failure."""
    found: list[AppleTrack] = []
    for country in storefronts:
        try:
            response = get(
                LOOKUP_URL,
                params={"id": apple_id, "country": country},
                timeout=TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            results = response.json().get("results") or []
        except (requests.RequestException, ValueError) as exc:
            log.info("Apple lookup of %s in %s failed: %s", apple_id, country, exc)
            continue
        for item in results:
            if item.get("wrapperType") not in (None, "track") or item.get("kind") not in (
                None,
                "song",
            ):
                continue
            title, artist = item.get("trackName"), item.get("artistName")
            duration = item.get("trackTimeMillis")
            if not (isinstance(title, str) and isinstance(artist, str)):
                continue
            if not isinstance(duration, int) or duration <= 0:
                continue
            track = AppleTrack(title, artist, duration)
            if all((t.title, t.artist) != (title, artist) for t in found):
                found.append(track)
    return found
