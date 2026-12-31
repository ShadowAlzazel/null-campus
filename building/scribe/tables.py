"""The book of a building that keeps a few tables: {"quests": {id: quest}, ..., "taking": true}.

Each thing in a table is a record of its own, `quests:<id>`, so a save writes only what changed. Anything
else is a record by its own name. Such a building kept all of it in <stem>.json before the scribe.
"""

from __future__ import annotations

from pathlib import Path

from building import scribe


def _records(state: dict, tables: tuple[str, ...]) -> dict:
    found = {}
    for name, value in state.items():
        if name in tables:
            found.update({f"{name}:{key}": record for key, record in value.items()})
        else:
            found[name] = value
    return found


def find(folder: Path, stem: str, tables: tuple[str, ...], ending: str = "") -> Path:
    return scribe.move_in(folder, stem, ending, folder / f"{stem}.json", lambda state: (_records(state, tables), []))


class Tables:
    def __init__(self, path: Path | None, tables: tuple[str, ...]):
        self.scribe = scribe.Scribe(path)
        self.tables = tables

    def state(self) -> dict:
        state: dict = {table: {} for table in self.tables}
        for name, value in self.scribe.records().items():
            table, _, key = name.partition(":")
            if key:
                state[table][key] = value
            else:
                state[name] = value
        return state

    def save(self, state: dict) -> None:
        self.scribe.save(_records(state, self.tables))


def back(folder: Path, stem: str, tables: tuple[str, ...], ending: str = "") -> str:
    path = scribe.find(folder, stem, ending)
    if not path.exists():
        return f"There is no {path}. Nothing was changed."
    kept = Tables(path, tables)
    state = kept.state()
    kept.scribe.close()
    return scribe.back(path, folder / f"{stem}.json", state)
