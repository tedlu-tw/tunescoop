"""Find the Spotify track for a recognized song.

Search order:
1. `isrc:<code>` when the recognized track has an ISRC.
2. `track:"<title>" artist:"<artist>"`.
3. A plain `<title> <artist>` query, for titles the field filters miss.

Every candidate must roughly match the recognized title and artist, and must
not be a different version (instrumental, remix, live, ...) unless the
recognized title says so.

When none passes and Shazam gave an Apple Music track ID, names spelled in
another script get a second chance (Shazam may say 田馥甄 where Spotify says
Hebe Tien). Apple's lookup gives the song's length and its names as other
countries' stores spell them (see recognition/apple.py). A candidate is then
accepted if its length is within LENGTH_TOLERANCE_MS of Apple's and either:
- its title matches and Spotify's own artist-filtered search returned it,
  so Spotify links the two artist names; or
- it matches the title and artist as another Apple store spells them.
Otherwise the result is "no match".
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

import spotipy

from tunescoop.recognition import apple
from tunescoop.recognition.models import Track

log = logging.getLogger(__name__)

# Spotify's search allows at most 10 results per request since February 2026.
SEARCH_LIMIT = 10
TITLE_THRESHOLD = 0.8
ARTIST_THRESHOLD = 0.8
# The same recording on two services differs by milliseconds; releases of
# one song (single, album, remaster) by up to a few seconds.
LENGTH_TOLERANCE_MS = 3000

VERSION_TAGS = (
    "instrumental",
    "karaoke",
    "remix",
    "live",
    "acoustic",
    "sped up",
    "slowed",
    "reverb",
    "nightcore",
    "cover",
    "demo",
    "a cappella",
    "acapella",
    "8d",
)

_ARTIST_SPLIT = re.compile(
    r"\s*(?:,|&|\+|/|、|\bx\b|\band\b|\bwith\b|\bfeat\.?|\bft\.?|\bfeaturing\b|\bvs\.?)\s*",
    re.IGNORECASE,
)
_BRACKETS = re.compile(r"[\(\[\{（【].*?[\)\]\}）】]")
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class Candidate:
    uri: str
    name: str
    artists: tuple[str, ...]
    isrc: str | None
    duration_ms: int | None = None


@dataclass(frozen=True)
class MatchResult:
    """`candidate` is None when nothing acceptable was found. `reason` says why."""

    candidate: Candidate | None
    reason: str
    query: str | None = None

    @property
    def matched(self) -> bool:
        return self.candidate is not None


def normalize(text: str) -> str:
    """Lowercase, strip accents and punctuation, collapse spaces."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = _PUNCT.sub(" ", text.casefold())
    return _SPACES.sub(" ", text).strip()


def core_title(title: str) -> str:
    """Title without bracketed parts or a ' - suffix' (e.g. '- Remastered 2011')."""
    stripped = _BRACKETS.sub(" ", title)
    stripped = re.split(r"\s+[-–—]\s+", stripped, maxsplit=1)[0]
    return normalize(stripped) or normalize(title)


def split_artists(artist: str) -> list[str]:
    parts = [normalize(p) for p in _ARTIST_SPLIT.split(artist)]
    return [p for p in parts if p]


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def title_similarity(recognized: str, candidate: str) -> float:
    a, b = core_title(recognized), core_title(candidate)
    if a == b:
        return 1.0
    return max(_ratio(a, b), _ratio(normalize(recognized), normalize(candidate)))


def artist_similarity(recognized: str, candidate_artists: tuple[str, ...]) -> float:
    """Best match between any recognized artist name and any Spotify artist."""
    wanted = split_artists(recognized) or [normalize(recognized)]
    have = [normalize(a) for a in candidate_artists if a]
    if not have:
        return 0.0
    best = max(_ratio(w, h) for w in wanted for h in have)
    joined = _ratio(normalize(recognized), normalize(" ".join(candidate_artists)))
    return max(best, joined)


def version_tags(title: str) -> set[str]:
    text = f" {normalize(title)} "
    return {tag for tag in VERSION_TAGS if f" {tag} " in text}


def parse_candidate(item: dict[str, Any]) -> Candidate | None:
    uri = item.get("uri")
    name = item.get("name")
    if not uri or not name or item.get("is_local"):
        return None
    artists = tuple(str(a.get("name")) for a in item.get("artists") or [] if a.get("name"))
    isrc = (item.get("external_ids") or {}).get("isrc")
    duration = item.get("duration_ms")
    return Candidate(
        uri=str(uri),
        name=str(name),
        artists=artists,
        isrc=isrc.upper() if isrc else None,
        duration_ms=duration if isinstance(duration, int) else None,
    )


def judge(track: Track, cand: Candidate) -> tuple[float, str | None]:
    """Return (score, rejection reason or None)."""
    t = title_similarity(track.title, cand.name)
    a = artist_similarity(track.artist, cand.artists)
    title_ok = t >= TITLE_THRESHOLD
    artist_ok = a >= ARTIST_THRESHOLD
    same_isrc = bool(track.isrc) and cand.isrc == track.isrc
    if same_isrc:
        # Same recording. Shazam and Spotify can spell a title or artist in
        # different scripts (for example Chinese vs. English), so one of the
        # two agreeing is enough.
        if not (title_ok or artist_ok):
            return t + a, f"same ISRC but title ({t:.2f}) and artist ({a:.2f}) differ"
        return t + a + 1.0, None
    if not title_ok:
        return t + a, f"title differs ({t:.2f})"
    if not artist_ok:
        return t + a, f"artist differs ({a:.2f})"
    extra = version_tags(cand.name) - version_tags(track.title)
    if extra:
        return t + a, f"different version ({', '.join(sorted(extra))})"
    return t + a, None


def _quote(value: str) -> str:
    return value.replace('"', " ").strip()


def _search(sp: spotipy.Spotify, query: str) -> list[Candidate]:
    result = sp.search(q=query, type="track", limit=SEARCH_LIMIT)
    items = ((result or {}).get("tracks") or {}).get("items") or []
    return [c for c in (parse_candidate(i) for i in items if i) if c]


def _best(track: Track, candidates: list[Candidate]) -> tuple[Candidate | None, str]:
    best: tuple[float, Candidate] | None = None
    rejections: list[str] = []
    for cand in candidates:
        score, rejection = judge(track, cand)
        if rejection:
            rejections.append(f"{cand.name!r} by {', '.join(cand.artists)}: {rejection}")
            continue
        if best is None or score > best[0]:
            best = (score, cand)
    for line in rejections:
        log.debug("Rejected %s", line)
    if best is None:
        return None, rejections[0] if rejections else "no results"
    return best[1], ""


def _only_artist_differs(track: Track, cand: Candidate) -> bool:
    """Title matches and it is the same version; only the artist's name differs."""
    _, rejection = judge(track, cand)
    if not (rejection and rejection.startswith("artist differs")):
        return False
    # judge() stops at the artist, before looking at the version.
    return not (version_tags(cand.name) - version_tags(track.title))


def _closest_length(cands: list[Candidate], length_ms: int) -> tuple[Candidate, int] | None:
    """The candidate nearest `length_ms`, if within the tolerance."""
    timed = [(abs(c.duration_ms - length_ms), c) for c in cands if c.duration_ms is not None]
    timed = [(d, c) for d, c in timed if d <= LENGTH_TOLERANCE_MS]
    if not timed:
        return None
    delta, cand = min(timed, key=lambda dc: dc[0])
    return cand, delta


def _with_apple_names(
    sp: spotipy.Spotify,
    track: Track,
    linked: list[Candidate],
    apple_lookup: Callable[[str], list[apple.AppleTrack]],
) -> MatchResult | None:
    """Second chance for names spelled in another script (see module docs)."""
    assert track.apple_music_id
    versions = apple_lookup(track.apple_music_id)
    if not versions:
        log.debug("Apple lookup found nothing for %s", track.apple_music_id)
        return None
    length = versions[0].duration_ms

    found = _closest_length(linked, length)
    if found:
        cand, delta = found
        return MatchResult(
            candidate=cand,
            reason=f"title matches, Spotify links the artist, length within {delta / 1000:.1f} s",
        )

    for version in versions:
        if (normalize(version.title), normalize(version.artist)) == (
            normalize(track.title),
            normalize(track.artist),
        ):
            continue
        alias = Track(version.title, version.artist, track.isrc, track.shazam_key, None)
        artists = split_artists(version.artist)
        primary = artists[0] if artists else version.artist
        query = f'track:"{_quote(version.title)}" artist:"{_quote(primary)}"'
        candidates = _search(sp, query)
        acceptable = [
            c for c in candidates if judge(alias, c)[1] is None or _only_artist_differs(alias, c)
        ]
        found = _closest_length(acceptable, length)
        if found:
            cand, delta = found
            return MatchResult(
                candidate=cand,
                reason=(
                    f"matches {version.title!r} by {version.artist} as Apple Music names it,"
                    f" length within {delta / 1000:.1f} s"
                ),
                query=query,
            )
    return None


def find_track(
    sp: spotipy.Spotify,
    track: Track,
    apple_lookup: Callable[[str], list[apple.AppleTrack]] = apple.lookup,
) -> MatchResult:
    """Search Spotify for `track` and return the best acceptable candidate."""
    title = core_title(track.title)
    artists = split_artists(track.artist)
    primary_artist = artists[0] if artists else track.artist

    attempts: list[tuple[str, str]] = []
    if track.isrc:
        attempts.append((f"isrc:{track.isrc}", "isrc"))
    attempts.append(
        (f'track:"{_quote(track.title)}" artist:"{_quote(primary_artist)}"', "title_artist")
    )
    attempts.append((f"{_quote(title)} {_quote(primary_artist)}", "text"))

    last_reason = "no results"
    # Title matches but the artist's name does not, from a search where
    # Spotify itself matched the artist filter.
    linked: list[Candidate] = []
    for query, how in attempts:
        candidates = _search(sp, query)
        log.debug("Query %r returned %d candidates", query, len(candidates))
        if how == "title_artist":
            linked = [c for c in candidates if _only_artist_differs(track, c)]
        cand, why_not = _best(track, candidates)
        if cand is not None:
            if how == "isrc":
                reason = "ISRC match"
            elif track.isrc and cand.isrc == track.isrc:
                reason = "title and artist match, same ISRC"
            else:
                reason = "title and artist match" + (" (text search)" if how == "text" else "")
            return MatchResult(candidate=cand, reason=reason, query=query)
        if why_not != "no results" or last_reason == "no results":
            # Keep a real rejection over a later empty search.
            last_reason = f"{how}: {why_not}"
    if track.apple_music_id:
        second = _with_apple_names(sp, track, linked, apple_lookup)
        if second is not None:
            return second
    return MatchResult(candidate=None, reason=f"no acceptable match ({last_reason})")
