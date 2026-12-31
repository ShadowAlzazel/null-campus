"""A hotel's book: its floors, rooms, guests and who holds what as records, and a room's chat as lines.

    python -m kinds.hotel.kept back     with the hotel stopped: write state.json again, for the version before this
"""

from __future__ import annotations

import json
import os
import sys
from itertools import islice
from pathlib import Path

from building import config, data, scribe

STEM = "hotel_state"
OLD = "state.json"  # what a hotel kept everything in, before the scribe


def _records(state: dict) -> dict:
    """A state, in the shape of the old state.json, as records. Its chat is lines, so it is left out."""
    held = state.get("hotel_ids") or {}
    found = {"floors": state.get("floors") or []}
    for room in state.get("colonies") or []:
        found[f"room:{room['id']}"] = {key: value for key, value in room.items() if key not in ("chat", "older")}
    for guest, record in (held.get("ids") or {}).items():
        found[f"guest:{guest}"] = record
    for table in ("seats", "waiting", "walking"):
        found[table] = held.get(table) or {}
    return found


def find(folder: Path, ending: str = "") -> Path:
    """Where the hotel's book is. The first time, all of state.json is copied into it, and state.json is left alone."""
    path, old = scribe.find(folder, STEM, ending), folder / OLD
    if path.exists() or not old.exists():
        return path
    try:
        state = json.loads(old.read_text(encoding="utf-8"))
        said = [(f"room:{room['id']}", line) for room in state.get("colonies") or [] for line in room.get("chat") or []]
        records = _records(state)
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as exc:
        raise RuntimeError(f"{old} cannot be read. It holds every room, note and hotel ID. Restore it from a backup.") from exc
    scribe.make(path, records, said)
    return path


class Kept:
    def __init__(self, path: Path | None):
        self.scribe = scribe.Scribe(path)

    def state(self, newest: int | None = None) -> dict:
        """Everything, in the shape of the old state.json. `newest` is how many lines of each room, or all."""
        rooms, guests, rest = [], {}, {}
        for name, value in self.scribe.records().items():
            kind, _, key = name.partition(":")
            if kind == "room":
                rooms.append({**value, "chat": list(islice(self.scribe.lines(name), newest))[::-1]})
            elif kind == "guest":
                guests[key] = value
            else:
                rest[kind] = value
        return {"floors": rest.pop("floors", []), "colonies": rooms, "hotel_ids": {"ids": guests, **rest}}

    def save(self, state: dict, room: str = "", line: dict | None = None) -> None:
        self.scribe.save(_records(state), [(f"room:{room}", line)] if line else ())

    def older(self, room: str, before: str, count: int, whispers: bool = False) -> tuple[list[dict], bool]:
        """The lines of a room just before this one, and whether there are more. Whispers only when asked for."""
        lines = (line for line in self.scribe.lines(f"room:{room}", before) if whispers or not line.get("to"))
        found = list(islice(lines, count + 1))
        return found[:count][::-1], len(found) > count


def back(folder: Path, ending: str = "") -> str:
    """Write state.json from the book and set the book aside, so the version before the scribe can start."""
    path, old = scribe.find(folder, STEM, ending), folder / OLD
    if not path.exists():
        return f"There is no {path}. Nothing was changed."
    kept = Kept(path)
    state = kept.state()
    kept.scribe.close()
    if old.exists():
        scribe.aside(old)
    data.write_json(old, state, indent=2)
    return f"{old} is written, with every line of chat. The book is set aside as {scribe.aside(path).name}."


if __name__ == "__main__":
    if sys.argv[1:] != ["back"]:
        sys.exit(__doc__)
    config.apply()
    print(back(data.folder(), os.environ.get("HOTEL_SCRIBE", "")))
