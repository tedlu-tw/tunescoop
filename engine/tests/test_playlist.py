from tunescoop.spotify.playlist import parse_playlist


def test_parse_new_items_field():
    p = parse_playlist(
        {
            "id": "p1",
            "name": "Mine",
            "owner": {"id": "me"},
            "collaborative": False,
            "items": {"total": 12},
        },
        "me",
    )
    assert (p.track_count, p.owned, p.modifiable) == (12, True, True)


def test_parse_old_tracks_field_and_foreign_playlist():
    p = parse_playlist(
        {
            "id": "p2",
            "name": "Theirs",
            "owner": {"id": "other"},
            "collaborative": False,
            "tracks": {"total": 3},
        },
        "me",
    )
    assert (p.track_count, p.owned, p.modifiable) == (3, False, False)


def test_parse_missing_count_and_collaborative():
    p = parse_playlist(
        {"id": "p3", "name": "Shared", "owner": {"id": "other"}, "collaborative": True}, "me"
    )
    assert p.track_count is None
    assert p.modifiable


class FakePlaylistSpotify:
    def __init__(self, pages):
        self.pages = pages
        self.added = []

    def playlist_items(self, playlist_id, limit):
        return self.pages[0]

    def next(self, page):
        return self.pages[page["next"]]

    def playlist_add_items(self, playlist_id, uris):
        self.added.append((playlist_id, uris))


def _entry(key, uri, isrc=None):
    return {key: {"uri": uri, "external_ids": {"isrc": isrc} if isrc else {}}}


def test_load_contents_reads_item_and_track_entries_across_pages():
    from tunescoop.spotify.playlist import load_contents

    sp = FakePlaylistSpotify(
        [
            {"items": [_entry("item", "u1", "aa1"), {"item": None}], "next": 1},
            {"items": [_entry("track", "u2")], "next": None},
        ]
    )
    contents = load_contents(sp, "pl")
    assert contents.uris == {"u1", "u2"}
    assert contents.isrcs == {"AA1"}


def test_add_track_skips_duplicates_and_remembers_adds():
    from tunescoop.spotify.playlist import PlaylistContents, add_track

    sp = FakePlaylistSpotify([])
    contents = PlaylistContents("pl", {"u1"}, {"ISRC1"})
    assert add_track(sp, contents, "u1").reason == "already in playlist"
    assert not add_track(sp, contents, "u9", "isrc1").added
    first = add_track(sp, contents, "u2", "ISRC2")
    assert first.added
    assert add_track(sp, contents, "u2").reason == "already in playlist"
    assert sp.added == [("pl", ["u2"])]
