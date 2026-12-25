"""Where kept files live: kept/ beside the code, or the folder NULLCOLONY_DATA names.

A folder outside the code is safer: nothing a redeploy does can reach it. A new folder starts empty, so a
building given its own folder is a new building, never a copy of another.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

KEPT = Path(__file__).resolve().parents[1] / "kept"

_lock = threading.Lock()


def folder() -> Path:
    chosen = os.environ.get("NULLCOLONY_DATA")
    return Path(chosen).expanduser().resolve() if chosen else KEPT


def path(name: str) -> Path:
    return folder() / name


def write_json(target: Path, payload, indent: int | None = None) -> None:
    """Write whole or not at all. A reader never sees half a file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        tmp = target.with_name(f"{target.name}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(payload, indent=indent), encoding="utf-8")
        tmp.replace(target)
