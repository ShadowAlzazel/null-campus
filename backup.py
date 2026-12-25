"""Backups of everything the buildings keep, and of the Turso databases, on the keeper's own machine.

    python backup.py key                      make a backup key, and backup.env to hold it
    python backup.py make                     make one backup now
    python backup.py check [file]             open a backup (the newest) and read everything in it
    python backup.py restore <file> <folder>  unpack one into a new folder

With [backup] folder set in colony.toml, colony.py makes one each day by itself. docs/BACKUPS.md is the
guide, with how to put a building or a database back.
"""

from __future__ import annotations

import argparse
import getpass
import os
import signal
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from building import backup, config
from connectors import turso

SECRETS = Path(__file__).resolve().parent / "backup.env"
KEY = "NULLCOLONY_BACKUP_KEY"
ADDRESS, TOKEN = "_TURSO_URL", "_TURSO_TOKEN"
EVERY, AGAIN = timedelta(days=1), timedelta(hours=1)

TEMPLATE = """# The backup key and the tokens the daily backup reads with. Never commit or share this file.
# Keep the key in your notes too: without it, no backup can be opened.
{key}={value}

# Each Turso database to copy: its address, and a token that can only read. Remove the # to use one.
# turso db tokens create <database> --read-only
#REGISTER_TURSO_URL=libsql://...
#REGISTER_TURSO_TOKEN=
#CONCIERGE_TURSO_URL=libsql://...
#CONCIERGE_TURSO_TOKEN=
"""


def secrets() -> dict[str, str]:
    """backup.env, with the environment winning."""
    found = {}
    if SECRETS.is_file():
        for line in SECRETS.read_text(encoding="utf-8").splitlines():
            name, sign, value = line.strip().partition("=")
            if sign and not name.startswith("#"):
                found[name.strip()] = value.strip().strip('"')
    return found | {name: value for name, value in os.environ.items() if name == KEY or name.endswith((ADDRESS, TOKEN))}


def the_key(asking: bool = False) -> str:
    key = secrets().get(KEY, "")
    if not key and asking:
        key = getpass.getpass("Backup key (paste it; it is not shown): ")
    if not key:
        raise backup.BackupError("There is no backup key. Make one: python backup.py key")
    return key


def the_folder() -> Path:
    chosen = os.environ.get("NULLCOLONY_BACKUP_FOLDER")
    if not chosen:
        raise backup.BackupError("Say where backups go: [backup] folder in colony.toml.")
    return Path(chosen).expanduser()


def copied() -> dict[str, bytes]:
    """Each Turso database backup.env names, as the bytes of a SQLite file."""
    found = secrets()
    copies = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name in sorted(name for name, value in found.items() if name.endswith(ADDRESS) and value):
            called = name.removesuffix(ADDRESS).lower()
            file = Path(tmp) / f"{called}.db"
            try:
                rows = turso.copy(found[name], found.get(name.removesuffix(ADDRESS) + TOKEN, ""), file)
            except turso.TursoError as exc:
                raise backup.BackupError(f"The {called} database was not copied. {exc}") from exc
            print(f"Copied the {called} database: {sum(rows.values())} rows in {len(rows)} tables.", flush=True)
            copies[called] = file.read_bytes()
    return copies


def make() -> None:
    key, into = the_key(), the_folder()
    keep = int(os.environ.get("NULLCOLONY_BACKUP_KEEP") or backup.KEEP)
    made = backup.make(into, key, copied(), config.where(), keep)
    print(f"Made and checked {made}.", flush=True)


def due(now: datetime) -> bool:
    last = backup.last_good()
    return last is None or now - datetime.fromisoformat(last) >= EVERY


def daily() -> None:
    """One good backup a day, for as long as this runs. After a failure it tries again in an hour."""
    # Stopped halfway, it still clears its unencrypted working copy.
    signal.signal(signal.SIGTERM, lambda _signum, _frame: sys.exit(0))
    while True:
        pause = 60.0
        if due(datetime.now(timezone.utc)):
            try:
                make()
            except (backup.BackupError, OSError) as exc:
                print(f"NO BACKUP was made. {exc}", flush=True)
                pause = AGAIN.total_seconds()
        time.sleep(pause)


def new_key() -> None:
    if SECRETS.exists():
        raise backup.BackupError(f"{SECRETS.name} is already here. Backups made with its key need that key, so it stays.")
    with open(os.open(SECRETS, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(TEMPLATE.format(key=KEY, value=backup.new_key()))
    print(f"Made a backup key in {SECRETS}. Copy it into your notes now: without it no backup can be opened.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Backups of everything the buildings keep.")
    todo = parser.add_subparsers(dest="todo", required=True)
    for name in ("key", "make", "daily"):
        todo.add_parser(name)
    todo.add_parser("check").add_argument("file", nargs="?", type=Path)
    restoring = todo.add_parser("restore")
    restoring.add_argument("file", type=Path)
    restoring.add_argument("folder", type=Path)
    args = parser.parse_args()
    try:
        config.apply()
        if args.todo == "key":
            new_key()
        elif args.todo == "make":
            make()
        elif args.todo == "daily":
            daily()
        elif args.todo == "check":
            found = [args.file] if args.file else backup.backups(the_folder())[-1:]
            if not found:
                raise backup.BackupError("There is no backup yet.")
            held = backup.check(found[0], the_key(asking=True))
            print(f"{found[0].name} opens, and all {len(held)} files in it are sound:", *held, sep="\n  ")
        else:
            held = backup.restore(args.file, the_key(asking=True), args.folder)
            print(f"Unpacked {len(held)} files into {args.folder}. docs/BACKUPS.md says where each goes.")
    except (backup.BackupError, config.ConfigError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
