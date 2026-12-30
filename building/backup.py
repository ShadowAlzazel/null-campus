"""One encrypted file that holds everything the buildings keep, checked after it is written.

What goes in: every file in the data folder, the colony.toml in use, and any databases handed over.
The key never goes in. Without it nobody can read a backup, the keeper included.
"""

from __future__ import annotations

import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from building import data, scribe

NOTE = "backup.json"  # in the data folder: when the last good backup was made
NAME = re.compile(r"null-campus-\d{8}T\d{6}Z\.backup")
SKIPPED = re.compile(r"\.tmp$|\.log(\.\d+)?$|\.db-(journal|wal|shm)$")
KEEP = 30


class BackupError(RuntimeError):
    pass


def new_key() -> str:
    from cryptography.fernet import Fernet

    return Fernet.generate_key().decode("ascii")


def _lock(key: str):
    from cryptography.fernet import Fernet

    try:
        return Fernet(key.strip().encode("ascii"))
    except ValueError as exc:
        raise BackupError("That is not a backup key. `python backup.py key` makes one.") from exc


def kept_files(folder: Path) -> dict[str, bytes]:
    """What is in the data folder, by its path there. Each is replaced whole, so it is read whole; a database is copied."""
    found = {}
    for file in sorted(folder.rglob("*")):
        if file.is_file() and not file.is_symlink() and file.name != NOTE and not SKIPPED.search(file.name):
            read = _read_database if file.suffix == ".db" else Path.read_bytes
            found[f"kept/{file.relative_to(folder).as_posix()}"] = read(file)
    return found


def _read_database(file: Path) -> bytes:
    """A database as it stood at one moment, though its building may be writing to it."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / file.name
        source, into = sqlite3.connect(file), sqlite3.connect(copy)
        try:
            source.backup(into)
        except sqlite3.Error as exc:
            raise BackupError(f"{file.name} is damaged: {exc}") from exc
        finally:
            source.close()
            into.close()
        return copy.read_bytes()


def _open(path: Path, key: str) -> zipfile.ZipFile:
    from cryptography.fernet import InvalidToken

    try:
        return zipfile.ZipFile(io.BytesIO(_lock(key).decrypt(path.read_bytes())))
    except OSError as exc:
        raise BackupError(f"{path} cannot be read: {exc}") from exc
    except (InvalidToken, zipfile.BadZipFile) as exc:
        raise BackupError(f"{path.name} does not open: the key is another one, or the file is damaged.") from exc


def check(path: Path, key: str) -> list[str]:
    """Open a backup and read everything in it. Returns what it holds, or raises over what is wrong."""
    with _open(path, key) as archive, tempfile.TemporaryDirectory() as tmp:
        names = archive.namelist()
        for name in names:
            content = archive.read(name)
            if name.endswith(".json"):
                try:
                    json.loads(content)
                except ValueError as exc:
                    raise BackupError(f"{name} is damaged: it is not JSON.") from exc
            elif name.endswith(".db"):
                copy = Path(tmp) / "checked.db"
                copy.write_bytes(content)
                _sound(copy, name)
            elif name.endswith(".jsonl"):
                copy = Path(tmp) / "checked.jsonl"
                copy.write_bytes(content)
                try:
                    scribe.open_book(copy).close()
                except scribe.ScribeError as exc:
                    raise BackupError(f"{name} is damaged: a line of it is not JSON.") from exc
    return names


def _sound(file: Path, name: str) -> None:
    db = sqlite3.connect(file)
    try:
        said = db.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.Error as exc:
        said = str(exc)
    finally:
        db.close()
    if said != "ok":
        raise BackupError(f"{name} is damaged: {said}")


def make(into: Path, key: str, databases: dict[str, bytes] | None = None, settings: Path | None = None,
         keep: int = KEEP, at: datetime | None = None) -> Path:
    """Write one backup, check it, and only then give it its name and let the oldest go."""
    source = data.folder()
    if not into.is_dir():
        raise BackupError(f"There is no folder {into}. Make it, or plug in the drive it is on.")
    if into.resolve().is_relative_to(source):
        raise BackupError("The backup folder is inside the data folder: losing one would lose both.")
    held = kept_files(source)
    if not held:
        raise BackupError(f"Nothing is kept in {source}. Is NULLCOLONY_DATA the folder your buildings use?")
    held |= {f"databases/{name}.db": content for name, content in (databases or {}).items()}
    if settings and settings.is_file():
        held["colony.toml"] = settings.read_bytes()
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in held.items():
            archive.writestr(name, content)
    at = at or datetime.now(timezone.utc)
    target = into / f"null-campus-{at:%Y%m%dT%H%M%SZ}.backup"
    part = into / "null-campus.part"
    part.write_bytes(_lock(key).encrypt(packed.getvalue()))
    try:
        check(part, key)
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
    data.write_json(data.path(NOTE), {"at": at.isoformat(timespec="seconds"), "file": target.name})
    for old in backups(into)[:-max(1, keep)]:
        old.unlink()
    return target


def backups(folder: Path) -> list[Path]:
    """The backups in a folder, oldest first. Nothing else in it is ever touched."""
    return sorted(file for file in folder.iterdir() if NAME.fullmatch(file.name))


def restore(path: Path, key: str, into: Path) -> list[str]:
    """Unpack a backup into a new, empty folder, never over files that are there."""
    names = check(path, key)
    if into.exists() and any(into.iterdir()):
        raise BackupError(f"{into} is not empty. Restore into a new folder, look at it, then use it.")
    into.mkdir(parents=True, exist_ok=True)
    os.chmod(into, 0o700)
    with _open(path, key) as archive:
        archive.extractall(into)
    return names


def last_good() -> str | None:
    """When the last good backup of this data folder was made, or None."""
    try:
        return json.loads(data.path(NOTE).read_text(encoding="utf-8"))["at"]
    except (OSError, ValueError, LookupError, TypeError):
        return None
