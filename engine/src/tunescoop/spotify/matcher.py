"""Find the Spotify track for a recognized song.

Search order:
1. `isrc:<code>` when the recognized track has an ISRC.
2. `track:"<title>" artist:"<artist>"`.
3. A plain `<title> <artist>` query, for titles the field filters miss.

Every candidate must roughly match the recognized title and artist, and must
not be a different version (instrumental, remix, live, ...) unless the
recognized title says so. Otherwise the result is "no match".
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

import spotipy

from tunescoop.recognition.models import Track

log = logging.getLogger(__name__)

# Spotify's search allows at most 10 results per request since February 2026.
SEARCH_LIMIT = 10
TITLE_THRESHOLD = 0.8
ARTIST_THRESHOLD = 0.8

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
    return Candidate(
        uri=str(uri), name=str(name), artists=artists, isrc=isrc.upper() if isrc else None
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


def find_track(sp: spotipy.Spotify, track: Track) -> MatchResult:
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
    for query, how in attempts:
        candidates = _search(sp, query)
        log.debug("Query %r returned %d candidates", query, len(candidates))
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
    return MatchResult(candidate=None, reason=f"no acceptable match ({last_reason})")
