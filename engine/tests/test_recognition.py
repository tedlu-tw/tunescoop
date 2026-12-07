import asyncio

import aiohttp
import pytest
from shazamio.exceptions import BadResponseStatus, FailedDecodeJson, RateLimited

from tunescoop.recognition.base import RecognitionError
from tunescoop.recognition.models import Track
from tunescoop.recognition.shazamio_impl import ShazamioRecognizer, parse_response

# Trimmed from a real ShazamIO 0.9.0 response (December 2026).
MATCH = {
    "matches": [{"id": "1", "offset": 3.2, "timeskew": -0.002, "frequencyskew": -0.0008}],
    "tagid": "abc",
    "track": {
        "key": "510926285",
        "title": "Fall Apart",
        "subtitle": "Discovery Zone",
        "isrc": "deya31900039",
        "images": {
            "coverart": "https://example.com/400.jpg",
            "coverarthq": "https://example.com/hq.jpg",
        },
    },
}


def test_parse_match():
    assert parse_response(MATCH) == Track(
        title="Fall Apart",
        artist="Discovery Zone",
        isrc="DEYA31900039",
        shazam_key="510926285",
        cover_url="https://example.com/hq.jpg",
    )


def test_parse_no_match():
    assert parse_response({"matches": [], "tagid": "abc", "retryms": 8000}) is None
    assert parse_response({}) is None


def test_parse_missing_optional_fields(caplog):
    resp = {"matches": [{}], "track": {"key": 7, "title": "T", "subtitle": "A"}}
    with caplog.at_level("DEBUG"):
        track = parse_response(resp)
    assert track == Track("T", "A", None, "7", None)
    assert "missing isrc and cover" in caplog.text


def test_parse_cover_falls_back_to_coverart():
    resp = {
        "matches": [{}],
        "track": {"key": "1", "title": "T", "subtitle": "A", "images": {"coverart": "c"}},
    }
    assert parse_response(resp).cover_url == "c"


def test_parse_unexpected_shape_logs_keys(caplog):
    resp = {"matches": [{}], "track": {"key": "1", "heading": {"title": "T"}}}
    with caplog.at_level("DEBUG"):
        assert parse_response(resp) is None
    assert "track keys ['heading', 'key']" in caplog.text


def _recognizer_raising(exc):
    rec = ShazamioRecognizer(timeout=0.2)

    async def fake(data, max_skew=None):
        if exc == "hang":
            await asyncio.sleep(5)
        raise exc

    rec._shazam.recognize = fake
    return rec


@pytest.mark.parametrize(
    ("exc", "code", "rate_limited"),
    [
        (RateLimited("429"), "rate_limited", True),
        (BadResponseStatus("500"), "recognition_failed", False),
        (FailedDecodeJson("html"), "recognition_failed", False),
        (aiohttp.ClientConnectionError("down"), "network", False),
        ("hang", "network", False),
    ],
)
def test_errors_become_recognition_error(exc, code, rate_limited):
    async def run():
        rec = _recognizer_raising(exc)
        try:
            with pytest.raises(RecognitionError) as err:
                await rec.recognize(b"wav")
        finally:
            await rec.close()
        return err.value

    err = asyncio.run(run())
    assert (err.code, err.rate_limited) == (code, rate_limited)


def test_recognize_returns_parsed_track():
    async def run():
        rec = ShazamioRecognizer()

        async def fake(data, max_skew=None):
            return MATCH

        rec._shazam.recognize = fake
        try:
            return await rec.recognize(b"wav")
        finally:
            await rec.close()

    assert asyncio.run(run()).title == "Fall Apart"


def test_parse_apple_music_id():
    resp = {
        "matches": [{}],
        "track": {
            "key": "276184737",
            "title": "A Little Happiness",
            "subtitle": "Hebe Tien",
            "hub": {
                "actions": [
                    {"name": "apple", "type": "applemusicplay", "id": "1019650261"},
                    {"name": "apple", "type": "uri", "uri": "https://example.com/p.m4a"},
                ]
            },
        },
    }
    assert parse_response(resp).apple_music_id == "1019650261"
    assert parse_response(MATCH).apple_music_id is None
