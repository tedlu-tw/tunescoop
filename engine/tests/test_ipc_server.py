import asyncio
import io
import json

from spotipy.exceptions import SpotifyException

from tunescoop.ipc import server as srv
from tunescoop.ipc.protocol import StateEvent, SummaryEvent
from tunescoop.session.runner import SessionSetupError
from tunescoop.spotify import auth
from tunescoop.spotify.matcher import Candidate, MatchResult
from tunescoop.spotify.playlist import AddResult


class FakeRunner:
    def __init__(self, emit, hold=True):
        self.emit = emit
        self.stopped = asyncio.Event()
        self.hold = hold

    def request_stop(self):
        self.stopped.set()

    async def run(self):
        self.emit(StateEvent("listening", 60))
        if self.hold:
            await self.stopped.wait()
        self.emit(StateEvent("stopping", None))
        self.emit(SummaryEvent(0, 0, 0, 1))
        self.emit(StateEvent("idle", None))


def run_server(lines, monkeypatch, signed_in=True, delay=0.05, configs=None):
    out = io.StringIO()
    cleaned = []

    def factory(cfg, sp, emit):
        if configs is not None:
            configs.append(cfg)

        async def cleanup():
            cleaned.append(
                (cfg.playlist_id, sp is not None) if cfg.playlist_id is None else cfg.playlist_id
            )

        return FakeRunner(emit), cleanup

    def fake_client():
        if not signed_in:
            raise auth.NotSignedInError("no")
        return object()

    monkeypatch.setattr(auth, "get_client", fake_client)
    monkeypatch.setattr(auth, "display_name", lambda sp: "Ted")
    monkeypatch.setattr(srv.config, "spotify_settings", lambda: None)

    async def main():
        server = srv.EngineServer(out, session_factory=factory)
        queue = asyncio.Queue()
        task = asyncio.create_task(server.serve(queue))
        for line in lines:
            queue.put_nowait(line)
            await asyncio.sleep(delay)
        queue.put_nowait(None)
        await asyncio.wait_for(task, 5)

    asyncio.run(main())
    return [json.loads(line) for line in out.getvalue().splitlines()], cleaned


def types(events):
    return [e["type"] + (f":{e['state']}" if e["type"] == "state" else "") for e in events]


START = '{"type":"start","duration_seconds":60,"playlist_id":"pl"}'


def test_auth_status_signed_in(monkeypatch):
    events, _ = run_server(['{"type":"auth_status"}'], monkeypatch)
    assert events[1] == {"type": "auth", "signed_in": True, "display_name": "Ted"}


def test_auth_status_signed_out(monkeypatch):
    events, _ = run_server(['{"type":"auth_status"}'], monkeypatch, signed_in=False)
    assert events[1] == {"type": "auth", "signed_in": False, "display_name": None}


def test_start_stop_session(monkeypatch):
    events, cleaned = run_server([START, '{"type":"stop"}'], monkeypatch)
    assert types(events) == [
        "state:idle",
        "state:listening",
        "state:stopping",
        "summary",
        "state:idle",
    ]
    assert cleaned == ["pl"]


def test_second_start_is_rejected(monkeypatch):
    events, _ = run_server([START, START, '{"type":"stop"}'], monkeypatch)
    errors = [e for e in events if e["type"] == "error"]
    assert [e["code"] for e in errors] == ["already_running"]


def test_stdin_close_stops_running_session(monkeypatch):
    events, cleaned = run_server([START], monkeypatch)
    assert types(events)[-3:] == ["state:stopping", "summary", "state:idle"]
    assert cleaned == ["pl"]


def test_start_when_signed_out(monkeypatch):
    events, _ = run_server([START], monkeypatch, signed_in=False)
    assert {"type": "auth", "signed_in": False, "display_name": None} in events
    assert any(e["type"] == "error" and e["code"] == "not_signed_in" for e in events)


def test_stop_when_idle_reports_idle(monkeypatch):
    events, _ = run_server(['{"type":"stop"}'], monkeypatch)
    assert types(events) == ["state:idle", "state:idle"]


def test_bad_command_is_reported_and_server_continues(monkeypatch):
    events, _ = run_server(["{oops", '{"type":"auth_status"}'], monkeypatch)
    assert events[1]["type"] == "error" and events[1]["code"] == "bad_command"
    assert events[2]["type"] == "auth"


def test_emit_survives_closed_output():
    class Broken(io.StringIO):
        def write(self, s):
            raise BrokenPipeError

    server = srv.EngineServer(Broken())
    server.emit(StateEvent("idle", None))
    server.emit(StateEvent("idle", None))  # no exception


def test_list_only_session_needs_no_sign_in(monkeypatch):
    start = '{"type":"start","duration_seconds":60,"playlist_id":null}'
    events, cleaned = run_server([start, '{"type":"stop"}'], monkeypatch, signed_in=False)
    assert not any(e["type"] == "error" for e in events)
    assert not any(e["type"] == "auth" for e in events)
    assert "state:listening" in types(events)
    assert cleaned == [(None, False)]  # no Spotify client was built


def test_start_passes_the_source_to_the_session(monkeypatch):
    configs = []
    start = '{"type":"start","duration_seconds":60,"playlist_id":null,"source":"system"}'
    run_server([start, '{"type":"stop"}'], monkeypatch, configs=configs)
    assert [c.source for c in configs] == ["system"]


# -- add_tracks ------------------------------------------------------------------


class FakeAddTarget:
    """Stands in for SpotifyTarget: songs by title decide what happens."""

    def __init__(self, sp, playlist_id, prepare_error=None):
        self.prepare_error = prepare_error
        self.in_playlist = {"spotify:track:Dup"}

    def prepare(self):
        if self.prepare_error:
            raise self.prepare_error

    def find(self, track):
        if track.title == "Missing":
            return MatchResult(None, "no acceptable match (no results)")
        if track.title == "Boom":
            raise SpotifyException(500, -1, "server error")
        if track.title == "Expired":
            raise SpotifyException(401, -1, "token expired")
        uri = f"spotify:track:{track.title}"
        return MatchResult(Candidate(uri, track.title, (track.artist,), track.isrc), "ISRC match")

    def add(self, cand):
        if cand.uri in self.in_playlist:
            return AddResult(False, "already in playlist")
        self.in_playlist.add(cand.uri)
        return AddResult(True, "added")


def add_command(*titles):
    tracks = [{"title": t, "artist": "A", "shazam_key": f"k-{t}"} for t in titles]
    return json.dumps({"type": "add_tracks", "playlist_id": "pl", "tracks": tracks})


def test_add_tracks_reports_each_song_and_a_total(monkeypatch):
    monkeypatch.setattr(srv, "SpotifyTarget", FakeAddTarget)
    events, _ = run_server([add_command("Song", "Dup", "Missing", "Boom")], monkeypatch)
    results = [(e["shazam_key"], e["outcome"]) for e in events if e["type"] == "add_result"]
    assert results == [
        ("k-Song", "added"),
        ("k-Dup", "duplicate"),
        ("k-Missing", "no_spotify_match"),
        ("k-Boom", "error"),
    ]
    assert [e for e in events if e["type"] == "add_done"] == [
        {"type": "add_done", "added": 1, "skipped": 2, "failed": 1}
    ]


def test_add_tracks_stops_when_sign_in_expires(monkeypatch):
    monkeypatch.setattr(srv, "SpotifyTarget", FakeAddTarget)
    events, _ = run_server([add_command("Song", "Expired", "Later")], monkeypatch)
    assert [e["outcome"] for e in events if e["type"] == "add_result"] == ["added"]
    assert any(e["type"] == "error" and e["code"] == "spotify_auth" for e in events)
    assert events[-1] == {"type": "add_done", "added": 1, "skipped": 0, "failed": 2}


def test_add_tracks_when_playlist_cannot_be_changed(monkeypatch):
    error = SessionSetupError("playlist_not_modifiable", "Not yours.")
    monkeypatch.setattr(
        srv, "SpotifyTarget", lambda sp, pl: FakeAddTarget(sp, pl, prepare_error=error)
    )
    events, _ = run_server([add_command("Song")], monkeypatch)
    assert any(e["type"] == "error" and e["code"] == "playlist_not_modifiable" for e in events)
    assert events[-1] == {"type": "add_done", "added": 0, "skipped": 0, "failed": 1}


def test_add_tracks_when_signed_out(monkeypatch):
    events, _ = run_server([add_command("Song", "Other")], monkeypatch, signed_in=False)
    assert any(e["type"] == "error" and e["code"] == "not_signed_in" for e in events)
    assert events[-1] == {"type": "add_done", "added": 0, "skipped": 0, "failed": 2}


def test_add_tracks_refused_during_a_session(monkeypatch):
    monkeypatch.setattr(srv, "SpotifyTarget", FakeAddTarget)
    events, _ = run_server([START, add_command("Song"), '{"type":"stop"}'], monkeypatch)
    assert any(e["type"] == "error" and e["code"] == "busy" for e in events)
    assert not any(e["type"] == "add_result" for e in events)
