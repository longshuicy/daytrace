"""SQLite storage for events, week/month summaries, cursors and metadata (kb.py adds its search index)."""

import json
import sqlite3
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from .models import Event, iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id          TEXT PRIMARY KEY,
  source      TEXT NOT NULL,
  source_id   TEXT,
  kind        TEXT NOT NULL,
  evidence    TEXT NOT NULL,
  start_at    TEXT NOT NULL,
  end_at      TEXT,
  category    TEXT NOT NULL,
  project     TEXT,
  title       TEXT,
  url         TEXT,
  sensitivity TEXT NOT NULL,
  attrs       TEXT,
  ingested_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_start ON events(start_at);

-- Week and month summaries, keyed "week:2026-10-18" / "month:2026-10".
CREATE TABLE IF NOT EXISTS day_summaries (
  day TEXT PRIMARY KEY, stats TEXT, narrative TEXT, model TEXT, generated_at TEXT
);
CREATE TABLE IF NOT EXISTS cursors (source TEXT PRIMARY KEY, value TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

UPSERT = """
INSERT INTO events (id, source, source_id, kind, evidence, start_at, end_at, category,
                    project, title, url, sensitivity, attrs, ingested_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(id) DO UPDATE SET
  -- A rescheduled meeting moves. An opened issue or PR keeps its creation time: GitHub's feed reports some late.
  start_at = CASE WHEN excluded.source_id LIKE 'opened:%' THEN min(events.start_at, excluded.start_at)
    ELSE excluded.start_at END,
  end_at = excluded.end_at, category = excluded.category,
  project = excluded.project, title = excluded.title, url = excluded.url,
  sensitivity = excluded.sensitivity, attrs = excluded.attrs, ingested_at = excluded.ingested_at
"""


class Store:
    def __init__(self, path: Path | str):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def upsert(self, events: list[Event], now: datetime) -> int:
        stamp = iso(now)
        rows = [
            (e.id, e.source, e.source_id, e.kind, e.evidence, e.start_at, e.end_at, e.category,
             e.project, e.title, e.url, e.sensitivity, json.dumps(e.attrs), stamp)
            for e in events
        ]
        with self.conn:
            self.conn.executemany(UPSERT, rows)
        return len(rows)

    def events_between(self, start: str, end: str) -> list[sqlite3.Row]:
        """Events overlapping [start, end)."""
        return self.conn.execute(
            "SELECT * FROM events WHERE start_at < ? AND COALESCE(end_at, start_at) >= ? "
            "ORDER BY start_at",
            (end, start),
        ).fetchall()

    def save_summary(self, day: str, stats: dict, narrative: str | None, model: str, now: datetime) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO day_summaries (day, stats, narrative, model, generated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(day) DO UPDATE SET stats = excluded.stats, narrative = excluded.narrative, "
                "model = excluded.model, generated_at = excluded.generated_at",
                (day, json.dumps(stats), narrative, model, iso(now)),
            )

    def summary(self, day: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM day_summaries WHERE day = ?", (day,)).fetchone()
        if not row:
            return None
        return {"stats": json.loads(row["stats"] or "{}"), "narrative": row["narrative"],
                "model": row["model"], "generated_at": row["generated_at"]}

    def has_source_ids(self, source: str, source_ids: list[str]) -> set[str]:
        found = set()
        for i in range(0, len(source_ids), 500):
            chunk = source_ids[i:i + 500]
            marks = ",".join("?" * len(chunk))
            rows = self.conn.execute(
                f"SELECT source_id FROM events WHERE source = ? AND source_id IN ({marks})",
                (source, *chunk),
            )
            found.update(r[0] for r in rows)
        return found

    def replace_window(self, source: str, start: str, end: str, keep_ids: set[str]) -> int:
        """Delete this source's events starting in [start, end) that are not in keep_ids."""
        rows = self.conn.execute(
            "SELECT id FROM events WHERE source = ? AND start_at >= ? AND start_at < ?", (source, start, end)
        ).fetchall()
        stale = [r[0] for r in rows if r[0] not in keep_ids]
        with self.conn:
            self.conn.executemany("DELETE FROM events WHERE id = ?", [(i,) for i in stale])
        return len(stale)

    def delete_between(self, start: str, end: str) -> int:
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM events WHERE start_at < ? AND COALESCE(end_at, start_at) >= ?",
                (end, start),
            )
        return cur.rowcount

    def retag(self, project_for_title: Callable[[str], str | None],
              is_private: Callable[[str], bool]) -> tuple[int, int]:
        """Apply title rules to stored events: make the ones a private rule now matches private, as intake would,
        and give the rest with no project the one their title names. Returns (tagged, made private)."""
        rows = self.conn.execute(
            "SELECT id, title, project FROM events WHERE sensitivity = 'normal' AND title IS NOT NULL").fetchall()
        hidden = [(r["id"],) for r in rows if is_private(r["title"])]
        gone = {i for i, in hidden}
        found = [(p, r["id"]) for r in rows
                 if r["id"] not in gone and not r["project"] and (p := project_for_title(r["title"]))]
        with self.conn:
            self.conn.executemany(
                "UPDATE events SET sensitivity = 'private', category = 'private', project = NULL, title = NULL, "
                "url = NULL, attrs = '{}' WHERE id = ?", hidden)
            self.conn.executemany("UPDATE events SET project = ? WHERE id = ?", found)
        return len(found), len(hidden)

    def backup(self, dest: Path) -> None:
        """A consistent copy of the whole database, even while a sync is writing."""
        target = sqlite3.connect(dest)
        try:
            self.conn.backup(target)
        finally:
            target.close()

    def start_over(self, zero: str) -> int:
        """Delete events that ended before zero and the week and month summaries, track from zero,
        and shrink the file. Cursors stay, so syncing carries on where it was."""
        with self.conn:
            cur = self.conn.execute("DELETE FROM events WHERE COALESCE(end_at, start_at) < ?", (zero,))
            self.conn.execute("DELETE FROM day_summaries")
            self.conn.execute("INSERT INTO meta (key, value) VALUES ('day_zero', ?) "
                              "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (zero,))
        self.conn.execute("VACUUM")
        return cur.rowcount

    def counts_by_source(self) -> dict[str, int]:
        rows = self.conn.execute("SELECT source, COUNT(*) FROM events GROUP BY source")
        return {r[0]: r[1] for r in rows}

    def get_meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def get_cursor(self, source: str) -> str | None:
        row = self.conn.execute("SELECT value FROM cursors WHERE source = ?", (source,)).fetchone()
        return row[0] if row else None

    def set_cursor(self, source: str, value: str, now: datetime) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO cursors (source, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(source) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (source, value, iso(now)),
            )
