"""SQLite storage for incidents, health samples and evaluation results."""
import json
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (id TEXT PRIMARY KEY, detected_at REAL, body TEXT);
CREATE TABLE IF NOT EXISTS samples (ts REAL, node TEXT, state TEXT, rps REAL, error_rate REAL, p95 REAL);
CREATE INDEX IF NOT EXISTS samples_ts ON samples (ts);
CREATE TABLE IF NOT EXISTS evaluations (created_at REAL, body TEXT);
"""


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def save_incident(self, inc: dict) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO incidents VALUES (?, ?, ?)",
                            (inc["id"], inc["detected_at"], json.dumps(inc)))

    def incident(self, incident_id: str) -> dict | None:
        row = self.db.execute("SELECT body FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        return json.loads(row["body"]) if row else None

    def incidents(self, start: float = 0, end: float = 1e12) -> list[dict]:
        rows = self.db.execute("SELECT body FROM incidents WHERE detected_at BETWEEN ? AND ?"
                               " ORDER BY detected_at", (start, end))
        return [json.loads(r["body"]) for r in rows]

    def save_samples(self, ts: float, rows: list[tuple]) -> None:
        with self.db:
            self.db.executemany("INSERT INTO samples VALUES (?, ?, ?, ?, ?, ?)",
                                [(ts, *row) for row in rows])
            self.db.execute("DELETE FROM samples WHERE ts < ?", (ts - 7 * 86400,))

    def samples(self, start: float, end: float) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM samples WHERE ts BETWEEN ? AND ? ORDER BY ts",
                               (start, end)).fetchall()

    def save_evaluation(self, created_at: float, body: dict) -> None:
        with self.db:
            self.db.execute("INSERT INTO evaluations VALUES (?, ?)", (created_at, json.dumps(body)))

    def latest_evaluation(self) -> dict | None:
        row = self.db.execute("SELECT body FROM evaluations ORDER BY created_at DESC LIMIT 1").fetchone()
        return json.loads(row["body"]) if row else None
