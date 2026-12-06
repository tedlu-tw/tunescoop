import csv
import json
import stat

from tunescoop.session.log import SessionLog


def test_writes_csv_and_jsonl(tmp_path):
    log = SessionLog(tmp_path / "logs", name="s1")
    log.start(playlist_id="p")
    log.outcome("added", title="T", artist="A", spotify_uri="u", elapsed_seconds=1.5)
    log.outcome("no_match", elapsed_seconds=8.5)
    log.end(added=1)
    log.close()

    rows = list(csv.DictReader(log.csv_path.open()))
    assert [r["outcome"] for r in rows] == ["added", "no_match"]
    assert rows[0]["title"] == "T" and rows[0]["spotify_uri"] == "u"
    records = [json.loads(line) for line in log.jsonl_path.read_text().splitlines()]
    assert [r.get("event") or r["outcome"] for r in records] == [
        "session_start",
        "added",
        "no_match",
        "session_end",
    ]
    for path in (log.csv_path, log.jsonl_path):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
