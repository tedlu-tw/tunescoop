import pytest

from tunescoop.recognition.models import Track
from tunescoop.spotify import matcher


def sp_track(name, artists, isrc=None, uri=None):
    return {
        "name": name,
        "artists": [{"name": a} for a in artists],
        "external_ids": {"isrc": isrc} if isrc else {},
        "uri": uri or f"spotify:track:{abs(hash((name, tuple(artists)))) % 10**8}",
        "is_local": False,
    }


class FakeSpotify:
    """Answers search() from a dict of query prefix -> list of track objects."""

    def __init__(self, answers):
        self.answers = answers
        self.queries = []

    def search(self, q, type, limit):
        assert limit <= 10
        self.queries.append(q)
        for prefix, items in self.answers.items():
            if q.startswith(prefix):
                return {"tracks": {"items": items}}
        return {"tracks": {"items": []}}


def track(title, artist, isrc=None):
    return Track(title=title, artist=artist, isrc=isrc, shazam_key="1", cover_url=None)


def test_isrc_match_is_used_first():
    sp = FakeSpotify(
        {"isrc:DEYA31900039": [sp_track("Fall Apart", ["Discovery Zone"], "DEYA31900039", "u1")]}
    )
    result = matcher.find_track(sp, track("Fall Apart", "Discovery Zone", "DEYA31900039"))
    assert result.candidate.uri == "u1"
    assert result.reason == "ISRC match"
    assert sp.queries == ["isrc:DEYA31900039"]


def test_fallback_skips_other_versions():
    sp = FakeSpotify(
        {
            "track:": [
                sp_track("Falling In Love - Instrumental", ["System Olympia"], uri="inst"),
                sp_track("Falling In Love - Remix", ["System Olympia", "P Nut"], uri="remix"),
                sp_track("Falling In Love", ["System Olympia", "P Nut"], uri="orig"),
            ]
        }
    )
    result = matcher.find_track(sp, track("Falling In Love", "System Olympia & P Nut"))
    assert result.candidate.uri == "orig"
    assert result.reason == "title and artist match"
    assert sp.queries[0] == 'track:"Falling In Love" artist:"system olympia"'


def test_wrong_title_returns_no_match():
    by_artist = [sp_track("Fall Apart", ["Discovery Zone"]), sp_track("Dream", ["Discovery Zone"])]
    sp = FakeSpotify({"track:": by_artist, "zzqx": by_artist})
    result = matcher.find_track(sp, track("Zzqx Nonexistent Xylophone", "Discovery Zone"))
    assert not result.matched
    assert "title differs" in result.reason


def test_wrong_artist_returns_no_match():
    sp = FakeSpotify({"track:": [sp_track("Yesterday", ["Some Cover Band"])]})
    result = matcher.find_track(sp, track("Yesterday", "The Beatles"))
    assert not result.matched
    assert "artist differs" in result.reason


def test_isrc_result_with_unrelated_title_and_artist_is_rejected_then_falls_back():
    sp = FakeSpotify(
        {
            "isrc:": [sp_track("Something Else", ["Nobody"], "XX0000000001", "wrong")],
            "track:": [sp_track("Real Song", ["Real Artist"], uri="right")],
        }
    )
    result = matcher.find_track(sp, track("Real Song", "Real Artist", "XX0000000001"))
    assert result.candidate.uri == "right"


def test_same_isrc_with_artist_in_other_script_is_accepted():
    sp = FakeSpotify({"isrc:": [sp_track("小幸運", ["Hebe Tien"], "TWA531500001", "u")]})
    result = matcher.find_track(sp, track("小幸運", "田馥甄", "TWA531500001"))
    assert result.candidate.uri == "u"


def test_live_allowed_when_recognized_title_says_live():
    sp = FakeSpotify({"track:": [sp_track("Numb - Live", ["Linkin Park"], uri="live")]})
    result = matcher.find_track(sp, track("Numb (Live)", "Linkin Park"))
    assert result.candidate.uri == "live"


def test_text_search_fallback():
    sp = FakeSpotify({"song a artist": [sp_track("Song A", ["Artist"], uri="t")]})
    result = matcher.find_track(sp, track("Song A", "Artist"))
    assert result.candidate.uri == "t"
    assert result.reason == "title and artist match (text search)"


@pytest.mark.parametrize(
    ("recognized", "spotify"),
    [
        ("Hey Jude", "Hey Jude - Remastered 2015"),
        ("Song (feat. Someone)", "Song"),
        ("Déjà Vu", "Deja Vu"),
        ("Don't Stop Me Now", "Don’t Stop Me Now"),
    ],
)
def test_title_variants_count_as_same(recognized, spotify):
    assert matcher.title_similarity(recognized, spotify) >= matcher.TITLE_THRESHOLD


@pytest.mark.parametrize(
    ("recognized", "spotify"),
    [
        ("Calvin Harris feat. Rihanna", ("Calvin Harris", "Rihanna")),
        ("Silk Sonic, Bruno Mars", ("Bruno Mars", "Anderson .Paak", "Silk Sonic")),
        ("BEYONCÉ", ("Beyoncé",)),
    ],
)
def test_artist_variants_count_as_same(recognized, spotify):
    assert matcher.artist_similarity(recognized, spotify) >= matcher.ARTIST_THRESHOLD


def test_split_artists():
    assert matcher.split_artists("A & B feat. C, D x E") == ["a", "b", "c", "d", "e"]


def test_local_and_incomplete_items_are_ignored():
    assert matcher.parse_candidate({"name": "x", "uri": "u", "is_local": True}) is None
    assert matcher.parse_candidate({"name": "x"}) is None
