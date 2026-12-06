"""Per-session log files: one CSV and one JSONL in the Tunescoop logs folder.

Every clip outcome is one row: added, skipped_duplicate,
skipped_no_spotify_match, no_match, repeat, or error. The JSONL file also
gets a session_start and session_end record.
"""

from __future__ import annotations

import csv
import json
import os
from datetime import datetime
from pathlib import Path
from typing import IO, Any

from tunescoop import config
from tunescoop.ipc.protocol import now_iso

CSV_FIELDS = (
    "at",
    "elapsed_seconds",
    "outcome",
    "title",
    "artist",
    "isrc",
    "shazam_key",
    "spotify_uri",
    "reason",
)


class SessionLog:
    def __init__(self, directory: Path = config.LOG_DIR, name: str | None = None) -> None:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = name or datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.csv_path = directory / f"{name}.csv"
        self.jsonl_path = directory / f"{name}.jsonl"
        self._csv_file: IO[str] = open(self.csv_path, "w", newline="", encoding="utf-8")  # noqa: SIM115
        self._jsonl_file: IO[str] = open(self.jsonl_path, "w", encoding="utf-8")  # noqa: SIM115
        for path in (self.csv_path, self.jsonl_path):
            os.chmod(path, 0o600)
        self._csv = csv.DictWriter(self._csv_file, fieldnames=CSV_FIELDS, extrasaction="ignore")
        self._csv.writeheader()
        self._csv_file.flush()

    def _write_json(self, record: dict[str, Any]) -> None:
        self._jsonl_file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._jsonl_file.flush()

    def start(self, **details: Any) -> None:
        self._write_json({"at": now_iso(), "event": "session_start", **details})

    def outcome(self, outcome: str, **fields: Any) -> None:
        row = {"at": now_iso(), "outcome": outcome, **fields}
        self._csv.writerow(row)
        self._csv_file.flush()
        self._write_json(row)

    def end(self, **details: Any) -> None:
        self._write_json({"at": now_iso(), "event": "session_end", **details})

    def close(self) -> None:
        self._csv_file.close()
        self._jsonl_file.close()
