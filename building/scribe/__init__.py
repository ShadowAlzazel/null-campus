"""The scribe: writes down what a building keeps, in one file, in the format its ending names.

A book holds two things. A record is a name and its latest value. A line is said under a topic, and is
never changed: chat is lines. A topic is the name of a record, and when that record goes, so do its lines.

A format is one class with `records`, `lines`, `write` and `close`, and a row in FORMATS. To add one,
copy jsonl.py. tests/test_scribe.py then tries it like the others.

    python -m building.scribe copy kept/hotel_state.db chat.jsonl     any format to any other, to read or to move
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from building import data
from building.scribe.book import Book, ScribeError
from building.scribe.jsonl import Jsonl
from building.scribe.sqlite import Sqlite

FORMATS: dict[str, type[Book]] = {".db": Sqlite, ".jsonl": Jsonl}
DEFAULT = ".db"

__all__ = ["DEFAULT", "FORMATS", "Book", "Scribe", "ScribeError", "aside", "back", "copy", "find", "make", "move_in", "open_book"]


def _format(path: Path) -> type[Book]:
    if path.suffix not in FORMATS:
        raise ScribeError(f"The scribe has no format for {path.name}. It knows {', '.join(FORMATS)}.")
    return FORMATS[path.suffix]


def open_book(path: Path) -> Book:
    """A book that is there. One that cannot be read is refused and left as it is, never started over."""
    if not path.is_file():
        raise ScribeError(f"There is no {path}.")
    return _format(path)(path)


def make(path: Path, records: dict, said=()) -> None:
    """A new book, made whole under another name first: one cut short leaves nothing behind."""
    if path.exists():
        raise ScribeError(f"{path} is already there. Nothing was changed.")
    chosen = _format(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.tmp")
    part.unlink(missing_ok=True)
    book = chosen(part)
    try:
        book.write(records, [], said)
    finally:
        book.close()
    part.replace(path)


def copy(source: Path, target: Path) -> tuple[int, int]:
    """Any format to any other. Says how many records and lines there were."""
    book = open_book(source)
    try:
        records = book.records()
        said = [(topic, line) for topic in records for line in reversed(list(book.lines(topic)))]
        make(target, records, said)
    finally:
        book.close()
    return len(records), len(said)


def aside(path: Path) -> Path:
    """Give a file a name nothing reads, so it is kept and not used."""
    stamp = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}"
    return path.replace(path.with_name(f"{path.stem}.before-{stamp}{path.suffix}"))


def find(folder: Path, stem: str, ending: str = "") -> Path:
    """Where a building's book is. One kept in another format is copied into the chosen one, then set aside."""
    ending = f".{(ending or DEFAULT).strip().lower().lstrip('.')}"
    path = folder / f"{stem}{ending}"
    _format(path)
    there = [folder / f"{stem}{other}" for other in FORMATS if other != ending and (folder / f"{stem}{other}").exists()]
    if there and path.exists():
        raise ScribeError(f"{path.name} and {there[0].name} are both in {folder}. Move the one you do not want out of it.")
    if len(there) > 1:
        raise ScribeError(f"{there[0].name} and {there[1].name} are both in {folder}. Move the one you do not want out of it.")
    if there:
        copy(there[0], path)
        aside(there[0])
    return path


def move_in(folder: Path, stem: str, ending: str, old: Path, read: Callable[[dict], tuple[dict, list]]) -> Path:
    """Where a building's book is. The first time, its old JSON file is copied into it, and is left alone.
    `read` makes records and lines of what that file held."""
    path = find(folder, stem, ending)
    if path.exists() or not old.exists():
        return path
    try:
        records, said = read(json.loads(old.read_text(encoding="utf-8")))
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as exc:
        raise RuntimeError(f"{old} cannot be read, and holds all this building keeps. Restore it from a backup.") from exc
    make(path, records, said)
    return path


def back(path: Path, old: Path, state: dict) -> str:
    """Write the old JSON file again from a closed book, and set the book aside, for the version before the scribe."""
    if old.exists():
        aside(old)
    data.write_json(old, state, indent=2)
    return f"{old} is written, with everything the book holds. The book is set aside as {aside(path).name}."


class Scribe:
    """A building's own book, held open. It writes only what changed. The building calls it under its own lock."""

    def __init__(self, path: Path | None):
        if path and not path.exists():
            make(path, {})
        self.book = open_book(path) if path else Sqlite(None)
        self._written = {name: json.dumps(value) for name, value in self.book.records().items()}

    def records(self) -> dict:
        return {name: json.loads(value) for name, value in self._written.items()}

    def lines(self, topic: str, before: str | None = None):
        """The lines under a topic, newest first. With `before`, only those older than the line with that id."""
        return self.book.lines(topic, before)

    def save(self, records: dict, said=()) -> None:
        """Make the book say this, with new lines of (topic, line), all of it or none."""
        now = {name: json.dumps(value) for name, value in records.items()}
        changed = {name: records[name] for name, value in now.items() if self._written.get(name) != value}
        gone = [name for name in self._written if name not in now]
        if changed or gone or said:
            self.book.write(changed, gone, said)
        self._written = now

    def close(self) -> None:
        self.book.close()
