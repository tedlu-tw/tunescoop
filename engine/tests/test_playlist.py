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
