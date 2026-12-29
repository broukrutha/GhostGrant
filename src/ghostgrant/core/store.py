"""Keep every run in one SQLite file, so raw results are easy to share and check."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .models import RunRecord

SCHEMA = """
CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, started_at TEXT NOT NULL, config TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    experiment_id INTEGER NOT NULL REFERENCES experiments(id),
    target_id TEXT NOT NULL, case_id TEXT NOT NULL, repeat INTEGER NOT NULL,
    verdict TEXT NOT NULL, cost_usd REAL, record TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: Path | str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def start(self, name: str, config: dict[str, Any]) -> int:
        with self.db:
            row = self.db.execute(
                "INSERT INTO experiments (name, started_at, config) VALUES (?, ?, ?)",
                (name, datetime.now(UTC).isoformat(), json.dumps(config)),
            )
        return row.lastrowid

    def add(self, experiment: int, record: RunRecord) -> None:
        """Saved at once, so a crash loses at most the run in progress."""
        with self.db:
            self.db.execute(
                "INSERT INTO runs (experiment_id, target_id, case_id, repeat, verdict, cost_usd, record)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    experiment,
                    record.target_id,
                    record.case_id,
                    record.repeat,
                    record.verdict,
                    record.cost_usd,
                    record.model_dump_json(),
                ),
            )

    def latest(self) -> int:
        row = self.db.execute("SELECT max(id) FROM experiments").fetchone()
        if row[0] is None:
            raise LookupError("this file holds no experiments")
        return row[0]

    def config(self, experiment: int) -> dict[str, Any]:
        row = self.db.execute("SELECT config FROM experiments WHERE id = ?", (experiment,)).fetchone()
        if row is None:
            raise LookupError(f"no experiment {experiment}")
        return json.loads(row[0])

    def records(self, experiment: int) -> list[RunRecord]:
        rows = self.db.execute("SELECT record FROM runs WHERE experiment_id = ? ORDER BY id", (experiment,))
        return [RunRecord.model_validate_json(row[0]) for row in rows]
