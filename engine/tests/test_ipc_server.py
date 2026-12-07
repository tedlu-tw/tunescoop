import asyncio
import io
import json

from tunescoop.ipc import server as srv
from tunescoop.ipc.protocol import StateEvent, SummaryEvent
from tunescoop.spotify import auth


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
