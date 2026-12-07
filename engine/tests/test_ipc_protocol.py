import json

import pytest

from tunescoop.ipc import protocol as p

EVENTS = [
    p.AuthEvent(True, "Ted"),
    p.AuthEvent(False, None),
    p.PlaylistsEvent(
        [p.PlaylistItem("id1", "Mine", 3, True), p.PlaylistItem("id2", "S", None, False)]
    ),
    p.StateEvent("listening", 600),
    p.StateEvent("idle", None),
    p.ScoopEvent("T", "A", None, "spotify:track:x", "2026-12-06T21:00:00+08:00"),
    p.FoundEvent("T", "A", "https://img", "2026-12-06T21:00:00+08:00"),
    p.SkippedEvent("T", "A", "no_spotify_match"),
    p.NoMatchEvent("2026-12-06T21:00:00+08:00"),
    p.ErrorEvent("rate_limited", "Slow down.", True),
    p.SummaryEvent(1, 2, 3, 900),
    p.AddResultEvent("123", "added", "spotify:track:x", "ISRC match"),
    p.AddDoneEvent(3, 1, 0),
]

# Field names per type, as in the protocol table. The Swift models mirror these.
EXPECTED_FIELDS = {
    "auth": {"signed_in", "display_name"},
    "playlists": {"items"},
    "state": {"state", "remaining_seconds"},
    "scoop": {"title", "artist", "cover_url", "spotify_uri", "at"},
    "found": {"title", "artist", "cover_url", "at", "isrc", "shazam_key", "apple_music_id"},
    "skipped": {"title", "artist", "reason"},
    "no_match": {"at"},
    "error": {"code", "message", "recoverable"},
    "summary": {"added", "skipped", "no_match", "duration_seconds", "found"},
    "add_result": {"shazam_key", "outcome", "spotify_uri", "detail"},
    "add_done": {"added", "skipped", "failed"},
}


@pytest.mark.parametrize("event", EVENTS, ids=lambda e: e.type)
def test_event_encodes_to_one_json_line_with_protocol_fields(event):
    line = p.encode_event(event)
    assert "\n" not in line
    data = json.loads(line)
    assert data["type"] == event.type
    assert set(data) - {"type"} == EXPECTED_FIELDS[event.type]


def test_playlist_items_have_protocol_fields():
    data = json.loads(p.encode_event(EVENTS[2]))
    assert data["items"][0] == {"id": "id1", "name": "Mine", "track_count": 3, "owned": True}


def test_non_ascii_is_kept():
    assert "顥天" in p.encode_event(p.AuthEvent(True, "Ted 顥天"))


@pytest.mark.parametrize(
    "command",
    [
        p.AuthStatusCommand(),
        p.SignInCommand(),
        p.CancelSignInCommand(),
        p.SignOutCommand(),
        p.ListPlaylistsCommand(),
        p.StartCommand(600, "pl", "mic"),
        p.StartCommand(None, "pl", "mic"),
        p.StopCommand(),
        p.AddTracksCommand(
            "pl",
            (p.TrackRef("T", "A", "123", "ISRC1", "999"), p.TrackRef("U", "B", "124")),
        ),
    ],
    ids=lambda c: c.type,
)
def test_command_round_trip(command):
    assert p.parse_command(p.encode_command(command)) == command


def test_start_source_defaults_to_mic():
    assert (
        p.parse_command('{"type":"start","duration_seconds":60,"playlist_id":"x"}').source == "mic"
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("nope", "Not valid JSON"),
        ("[1]", "JSON object"),
        ('{"type":"dance"}', "Unknown command"),
        ('{"type":"start","duration_seconds":"60","playlist_id":"x"}', "positive integer"),
        ('{"type":"start","duration_seconds":true,"playlist_id":"x"}', "positive integer"),
        ('{"type":"start","duration_seconds":-5,"playlist_id":"x"}', "positive integer"),
        ('{"type":"start","duration_seconds":60}', "playlist_id"),
        (
            '{"type":"start","duration_seconds":60,"playlist_id":"x","source":"radio"}',
            "use 'mic' or 'system'",
        ),
    ],
)
def test_bad_commands_raise(line, message):
    with pytest.raises(p.ProtocolError, match=message):
        p.parse_command(line)


def test_null_duration_means_no_limit():
    cmd = p.parse_command('{"type":"start","duration_seconds":null,"playlist_id":"x"}')
    assert cmd.duration_seconds is None
    assert '"duration_seconds":null' in p.encode_command(cmd)


def test_missing_duration_is_an_error_not_unlimited():
    with pytest.raises(p.ProtocolError, match="null for no limit"):
        p.parse_command('{"type":"start","playlist_id":"x"}')


def test_start_with_null_playlist_lists_only():
    cmd = p.parse_command('{"type":"start","duration_seconds":60,"playlist_id":null}')
    assert cmd.playlist_id is None
    assert json.loads(p.encode_command(cmd))["playlist_id"] is None


@pytest.mark.parametrize("value", ['""', "5", "false"])
def test_start_rejects_bad_playlist_id(value):
    with pytest.raises(p.ProtocolError, match="playlist_id"):
        p.parse_command(f'{{"type":"start","duration_seconds":60,"playlist_id":{value}}}')


def test_start_accepts_system_source():
    line = '{"type":"start","duration_seconds":60,"playlist_id":null,"source":"system"}'
    assert p.parse_command(line).source == "system"


def test_silence_event_encodes():
    assert json.loads(p.encode_event(p.SilenceEvent("2026-12-07T10:00:00+08:00"))) == {
        "type": "silence",
        "at": "2026-12-07T10:00:00+08:00",
    }


@pytest.mark.parametrize(
    ("line", "message"),
    [
        (
            '{"type":"add_tracks","tracks":[{"title":"T","artist":"A","shazam_key":"1"}]}',
            "playlist_id",
        ),
        ('{"type":"add_tracks","playlist_id":"pl","tracks":[]}', "non-empty"),
        (
            '{"type":"add_tracks","playlist_id":"pl","tracks":[{"title":"T","artist":"A"}]}',
            "shazam_key",
        ),
        (
            '{"type":"add_tracks","playlist_id":"pl","tracks":[{"title":"T","artist":"A","shazam_key":"1","isrc":5}]}',
            "strings or null",
        ),
    ],
)
def test_bad_add_tracks_raise(line, message):
    with pytest.raises(p.ProtocolError, match=message):
        p.parse_command(line)


def test_add_tracks_size_is_limited():
    track = {"title": "T", "artist": "A", "shazam_key": "1"}
    line = json.dumps({"type": "add_tracks", "playlist_id": "pl", "tracks": [track] * 501})
    with pytest.raises(p.ProtocolError, match="at most 500"):
        p.parse_command(line)
