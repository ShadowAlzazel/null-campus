"""A book as a SQLite file: the default. Quick however long it gets, and any SQLite viewer opens it."""

from __future__ import annotations

import json
import sqlite3

from building.scribe.book import Book, damaged

# seq is the order in which lines were said. What a line holds is JSON, so a building may add to it.
SCHEMA = """
BEGIN;
CREATE TABLE record (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE line (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    id TEXT NOT NULL,
    said TEXT NOT NULL,
    UNIQUE (topic, id)
);
CREATE INDEX line_of_a_topic ON line (topic, seq);
COMMIT;
"""


class Sqlite(Book):
    def __init__(self, path):
        new = not path or not path.exists()
        self._db = sqlite3.connect(path or ":memory:", check_same_thread=False)
        try:
            if new:
                self._db.executescript(SCHEMA)
            self._db.execute("SELECT name, value FROM record LIMIT 1")
            self._db.execute("SELECT seq, topic, id, said FROM line LIMIT 1")
        except sqlite3.Error as exc:
            self._db.close()
            raise damaged(path) from exc

    def records(self):
        return {name: json.loads(value) for name, value in self._db.execute("SELECT name, value FROM record ORDER BY rowid")}

    def lines(self, topic, before=None):
        ask, given = "SELECT said FROM line WHERE topic = ?", [topic]
        if before is not None:
            ask += " AND seq < (SELECT seq FROM line WHERE topic = ? AND id = ?)"
            given += [topic, before]
        for (said,) in self._db.execute(f"{ask} ORDER BY seq DESC", given):
            yield json.loads(said)

    def write(self, changed, gone, said):
        with self._db:
            for name in gone:
                self._db.execute("DELETE FROM record WHERE name = ?", (name,))
                self._db.execute("DELETE FROM line WHERE topic = ?", (name,))
            for name, value in changed.items():
                self._db.execute(
                    "INSERT INTO record VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value",
                    (name, json.dumps(value)))
            for topic, line in said:
                self._db.execute("INSERT INTO line (topic, id, said) VALUES (?, ?, ?)", (topic, line["id"], json.dumps(line)))

    def close(self):
        self._db.close()
