"""What every format must do. The rest of the scribe, and every building, uses only this."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path


class ScribeError(RuntimeError):
    pass


def damaged(path: Path | None) -> ScribeError:
    return ScribeError(f"{path} cannot be read, and holds all this building keeps. Restore it from a backup.")


class Book:
    def __init__(self, path: Path | None):
        """Open the file, or start it when it is not there. One that cannot be read raises `damaged`."""
        raise NotImplementedError

    def records(self) -> dict:
        """Every record by name, in the order they were first written."""
        raise NotImplementedError

    def lines(self, topic: str, before: str | None = None) -> Iterator[dict]:
        """A topic's lines, newest first. With `before`, only those older than the line with that id."""
        raise NotImplementedError

    def write(self, changed: dict, gone: Iterable[str], said: Iterable[tuple[str, dict]]) -> None:
        """Set records, drop records with the lines under them, and add lines as (topic, line). All or none."""
        raise NotImplementedError

    def close(self) -> None:
        """Nothing is written after this."""
