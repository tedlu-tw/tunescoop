import pytest

from tunescoop.recognition.apple import AppleTrack
from tunescoop.recognition.models import Track
from tunescoop.spotify import matcher


def sp_track(name, artists, isrc=None, uri=None, duration_ms=None):
    item = {
        "name": name,
        "artists": [{"name": a} for a in artists],
        "external_ids": {"isrc": isrc} if isrc else {},
        "uri": uri or f"spotify:track:{abs(hash((name, tuple(artists)))) % 10**8}",
        "is_local": False,
    }
    if duration_ms is not None:
        item["duration_ms"] = duration_ms
    return item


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


def track(title, artist, isrc=None, apple_music_id=None):
    return Track(
        title=title,
        artist=artist,
        isrc=isrc,
        shazam_key="1",
        cover_url=None,
        apple_music_id=apple_music_id,
    )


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


# -- Names in another script, with Apple's lookup ------------------------------

HEBE = sp_track(
    "小幸運 - 電影《我的少女時代》主題曲", ["Hebe Tien"], uri="hebe", duration_ms=265521
)
COVER = sp_track("小幸運", ["Ariel Tsai"], uri="cover", duration_ms=214177)
APPLE = [
    AppleTrack("A Little Happiness", "Hebe Tien", 265522),
    AppleTrack("小幸運", "田馥甄", 265522),
]


def apple_lookup(versions):
    calls = []

    def lookup(apple_id):
        calls.append(apple_id)
        return versions

    lookup.calls = calls
    return lookup


def test_artist_in_other_script_accepted_when_spotify_links_it_and_length_matches():
    sp = FakeSpotify({'track:"小幸運" artist:"田馥甄"': [HEBE, COVER]})
    lookup = apple_lookup(APPLE)
    result = matcher.find_track(sp, track("小幸運", "田馥甄", apple_music_id="1"), lookup)
    assert result.candidate.uri == "hebe"
    assert "Spotify links the artist" in result.reason
    assert lookup.calls == ["1"]


def test_title_in_other_script_found_with_apple_names():
    sp = FakeSpotify({'track:"小幸運" artist:"田馥甄"': [HEBE]})
    result = matcher.find_track(
        sp, track("A Little Happiness", "Hebe Tien", apple_music_id="1"), apple_lookup(APPLE)
    )
    assert result.candidate.uri == "hebe"
    assert "as Apple Music names it" in result.reason


def test_length_too_different_is_rejected():
    longer = [AppleTrack(v.title, v.artist, v.duration_ms + 3001) for v in APPLE]
    sp = FakeSpotify({'track:"小幸運"': [HEBE, COVER]})
    for recognized in (
        track("小幸運", "田馥甄", apple_music_id="1"),
        track("A Little Happiness", "Hebe Tien", apple_music_id="1"),
    ):
        assert not matcher.find_track(sp, recognized, apple_lookup(longer)).matched


def test_other_version_is_not_accepted_even_with_matching_length():
    live = sp_track("小幸運 - Live", ["Hebe Tien"], uri="live", duration_ms=265000)
    sp = FakeSpotify({'track:"小幸運" artist:"田馥甄"': [live]})
    result = matcher.find_track(
        sp, track("小幸運", "田馥甄", apple_music_id="1"), apple_lookup(APPLE)
    )
    assert not result.matched


def test_apple_is_not_asked_when_the_normal_search_matches():
    sp = FakeSpotify({"track:": [sp_track("Yesterday", ["The Beatles"], uri="y")]})
    lookup = apple_lookup(APPLE)
    result = matcher.find_track(sp, track("Yesterday", "The Beatles", apple_music_id="1"), lookup)
    assert result.candidate.uri == "y"
    assert lookup.calls == []


def test_without_apple_id_or_apple_answer_the_result_is_no_match():
    sp = FakeSpotify({'track:"小幸運" artist:"田馥甄"': [HEBE]})
    assert not matcher.find_track(sp, track("小幸運", "田馥甄"), apple_lookup(APPLE)).matched
    assert not matcher.find_track(
        sp, track("小幸運", "田馥甄", apple_music_id="1"), apple_lookup([])
    ).matched
