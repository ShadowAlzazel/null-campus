"""Copy a Turso database into a SQLite file, over HTTP, with a token that can only read.

Everything is read in one transaction, so the copy is one moment of the database.
"""

from __future__ import annotations

import base64
import json
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path

PAGE = 200  # rows a request: Turso refuses a reply that is too large
TIMEOUT = 30
INTERNAL = ("sqlite_", "libsql_", "_litestream")


class TursoError(RuntimeError):
    pass


def _value(cell: dict):
    kind = cell["type"]
    if kind == "null":
        return None
    if kind == "blob":
        text = cell["base64"]
        return base64.b64decode(text + "=" * (-len(text) % 4))
    return {"integer": int, "float": float, "text": str}[kind](cell["value"])


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class Reading:
    """One read transaction. Used with `with`, and closed at its end."""

    def __init__(self, url: str, token: str = "") -> None:
        self.url = url.strip().replace("libsql://", "https://", 1).rstrip("/")
        self.headers = {"Content-Type": "application/json"}
        if token:
            self.headers["Authorization"] = f"Bearer {token}"
        self.baton: str | None = None

    def _ask(self, request: dict) -> dict:
        body = json.dumps({"baton": self.baton, "requests": [request]}).encode("utf-8")
        asked = urllib.request.Request(f"{self.url}/v2/pipeline", data=body, headers=self.headers)
        try:
            with urllib.request.urlopen(asked, timeout=TIMEOUT) as answer:
                said = json.loads(answer.read().decode("utf-8"))
            self.baton = said.get("baton")
            self.url = (said.get("base_url") or self.url).rstrip("/")
            result = said["results"][0]
        except urllib.error.HTTPError as exc:
            raise TursoError(f"Turso answered {exc.code}. Is the token right, and still good?") from exc
        except (OSError, ValueError, LookupError) as exc:
            raise TursoError(f"Turso did not answer: {exc}") from exc
        if result["type"] != "ok":
            raise TursoError(f"Turso refused: {result['error'].get('message')}")
        return result["response"]

    def rows(self, sql: str) -> list[tuple]:
        done = self._ask({"type": "execute", "stmt": {"sql": sql}})["result"]
        return [tuple(_value(cell) for cell in row) for row in done["rows"]]

    def __enter__(self) -> Reading:
        self.rows("BEGIN TRANSACTION READONLY")
        return self

    def __exit__(self, kind, _error, _trace) -> None:
        try:
            self._ask({"type": "close"})
        except TursoError:
            if kind is None:
                raise


def copy(url: str, token: str, target: Path) -> dict[str, int]:
    """Write the database to a new SQLite file. Returns how many rows each table has."""
    with Reading(url, token) as turso:
        schema = [row for row in turso.rows("SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL")
                  if not row[1].startswith(INTERNAL)]
        tables = [(name, sql) for kind, name, sql in schema if kind == "table"]
        virtual = [name for name, sql in tables if sql.upper().startswith("CREATE VIRTUAL")]
        if virtual:
            raise TursoError(f"This cannot copy a virtual table yet: {', '.join(virtual)}.")
        db = sqlite3.connect(target)
        try:
            counts = {}
            for name, sql in tables:
                db.execute(sql)
                counts[name] = _copy_rows(turso, db, _quoted(name))
            # After the rows: a trigger that guards new rows would refuse the old ones.
            for kind in ("index", "view", "trigger"):
                for sql in (row[2] for row in schema if row[0] == kind):
                    db.execute(sql)
            db.commit()
            # The mode Turso's own files are in, for `turso db create --from-file`.
            db.execute("PRAGMA journal_mode = WAL")
        except sqlite3.Error as exc:
            raise TursoError(f"The copy could not be written: {exc}") from exc
        finally:
            db.close()
    return counts


def _copy_rows(turso: Reading, db: sqlite3.Connection, table: str) -> int:
    expected = turso.rows(f"SELECT count(*) FROM {table}")[0][0]
    copied = 0
    while copied < expected:
        page = turso.rows(f"SELECT * FROM {table} LIMIT {PAGE} OFFSET {copied}")
        if not page:
            raise TursoError(f"{table} gave {copied} of its {expected} rows.")
        db.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(page[0]))})", page)
        copied += len(page)
    return copied
