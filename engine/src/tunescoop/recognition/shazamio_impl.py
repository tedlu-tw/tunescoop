"""Recognizer backed by ShazamIO (an unofficial Shazam client)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp
from aiohttp_retry import ExponentialRetry
from shazamio import Shazam
from shazamio.client import HTTPClient
from shazamio.exceptions import BadContentType, BadResponseStatus, FailedDecodeJson, RateLimited

from tunescoop.recognition.base import RecognitionError
from tunescoop.recognition.models import Track

log = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 20.0


def _str_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def parse_response(response: dict[str, Any]) -> Track | None:
    """Turn a ShazamIO `recognize` response into a Track, or None for no match.

    Observed shape (ShazamIO 0.9.0, December 2026): a match has a non-empty
    `matches` list and a `track` object with `key` (a string), `title`,
    `subtitle` (the artist), `isrc`, and `images.coverarthq` /
    `images.coverart`. `hub.actions` has an entry with type `applemusicplay`
    whose `id` is the Apple Music track ID. No match gives an empty
    `matches` list and no `track`.
    """
    track = response.get("track")
    if not response.get("matches") or not isinstance(track, dict):
        return None

    title = _str_or_none(track.get("title"))
    artist = _str_or_none(track.get("subtitle"))
    key = _str_or_none(track.get("key"))
    if not (title and artist and key):
        log.debug(
            "Unexpected Shazam track shape; top-level keys %s, track keys %s",
            sorted(response),
            sorted(track),
        )
        return None

    images = track.get("images")
    images = images if isinstance(images, dict) else {}
    cover = _str_or_none(images.get("coverarthq")) or _str_or_none(images.get("coverart"))
    isrc = _str_or_none(track.get("isrc"))
    if isrc is None or cover is None:
        log.debug(
            "Shazam track %r missing %s; track keys %s",
            title,
            " and ".join(n for n, v in (("isrc", isrc), ("cover", cover)) if v is None),
            sorted(track),
        )
    return Track(
        title=title,
        artist=artist,
        isrc=isrc.upper() if isrc else None,
        shazam_key=key,
        cover_url=cover,
        apple_music_id=_apple_music_id(track),
    )


def _apple_music_id(track: dict[str, Any]) -> str | None:
    hub = track.get("hub")
    actions = hub.get("actions") if isinstance(hub, dict) else None
    for action in actions if isinstance(actions, list) else []:
        if isinstance(action, dict) and action.get("type") == "applemusicplay":
            value = _str_or_none(action.get("id"))
            if value and value.isdigit():
                return value
    return None


class ShazamioRecognizer:
    """Sends WAV bytes to Shazam and returns the matched track.

    `max_skew` is passed to ShazamIO; when set, matches whose time or
    frequency skew exceeds it are treated as no match. Off by default.
    """

    def __init__(
        self,
        max_skew: float | None = None,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ) -> None:
        # ShazamIO's default client retries up to 20 times, including on 429.
        # Retry briefly on server errors only; the session loop owns backoff.
        http_client = HTTPClient(
            retry_options=ExponentialRetry(
                attempts=2, start_timeout=0.5, max_timeout=2.0, statuses={500, 502, 503, 504}
            )
        )
        self._http_client = http_client
        self._shazam = Shazam(http_client=http_client)
        self._max_skew = max_skew
        self._timeout = timeout

    async def recognize(self, wav: bytes) -> Track | None:
        try:
            response = await asyncio.wait_for(
                self._shazam.recognize(wav, max_skew=self._max_skew), self._timeout
            )
        except RateLimited as exc:
            log.debug("Shazam rate limit: %s", exc)
            raise RecognitionError(
                "Shazam is limiting requests. Waiting before the next try.",
                code="rate_limited",
                rate_limited=True,
            ) from exc
        except (BadResponseStatus, BadContentType, FailedDecodeJson) as exc:
            log.debug("Shazam bad answer: %s", exc)
            raise RecognitionError("Shazam gave an unusable answer.") from exc
        except asyncio.TimeoutError as exc:
            raise RecognitionError("Shazam did not answer in time.", code="network") from exc
        except aiohttp.ClientError as exc:
            log.debug("Shazam connection error: %r", exc)
            raise RecognitionError("Could not reach Shazam.", code="network") from exc
        if not isinstance(response, dict):
            raise RecognitionError(f"Shazam returned {type(response).__name__}, expected an object")

        if log.isEnabledFor(logging.DEBUG):
            matches = response.get("matches") or []
            if matches:
                m = matches[0]
                log.debug(
                    "Shazam match: %d candidates, timeskew=%s frequencyskew=%s",
                    len(matches),
                    m.get("timeskew"),
                    m.get("frequencyskew"),
                )
        return parse_response(response)

    async def close(self) -> None:
        await self._http_client.close()
