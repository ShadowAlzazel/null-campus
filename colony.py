"""Run several buildings together, in one terminal.

From the repo root:

    python colony.py                          check, then run a hotel, an office and an exchange
    python colony.py --only hotel,workshop    only these
    python colony.py --check                  only check

With [backup] folder set, it also makes one backup a day (backup.py).
What starts can also be set in colony.toml ([colony] only). Each building's lines are marked with its
name. One that stops is started again, waiting longer each time it stops quickly. Ctrl+C stops them
all. An office always starts sealed: after any start or restart, open its gate on this machine.
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from building import config
from kinds import preflight

ROOT = Path(__file__).resolve().parent
# A workshop starts only when named.
USUAL = ["hotel", "office", "exchange"]
FIRST_WAIT, LONGEST_WAIT, STEADY = 2, 60, 60


class Running:
    """One building's process, started again whenever it stops."""

    def __init__(self, kind: str, command: list[str] | None = None, clock=time.monotonic):
        self.kind = kind
        self.command = command or [sys.executable, "-u", str(ROOT / "serve.py"), kind]
        self.clock = clock
        self.process: subprocess.Popen | None = None
        self.started = 0.0
        self.wait = FIRST_WAIT
        self.due: float | None = None

    def start(self) -> None:
        self.due = None
        self.process = subprocess.Popen(
            self.command, cwd=ROOT, env=dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
        )
        self.started = self.clock()
        threading.Thread(target=self._repeat, args=(self.process.stdout,), daemon=True).start()

    def _repeat(self, lines) -> None:
        for line in lines:
            # One write a line, or two buildings speaking at once run together.
            print(f"[{self.kind}] {line.rstrip()}\n", end="", flush=True)

    def watch(self) -> None:
        if self.process is None or self.process.poll() is None:
            return
        if self.due is None:
            if self.clock() - self.started > STEADY:
                self.wait = FIRST_WAIT
            print(f"[colony] {self.kind} stopped (exit {self.process.returncode}). Starting it again in {self.wait}s.", flush=True)
            self.due = self.clock() + self.wait
            self.wait = min(self.wait * 2, LONGEST_WAIT)
        elif self.clock() >= self.due:
            self.start()

    def ask_to_stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()

    def stop(self) -> None:
        self.ask_to_stop()
        if self.process:
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()


def stop_on_signals() -> None:
    """Any request to stop counts, not only Ctrl+C: kill, a service manager, or Windows closing the
    console. Otherwise the buildings would be left running without this."""
    def stop(_signum, _frame):
        raise KeyboardInterrupt

    for name in ("SIGINT", "SIGTERM", "SIGBREAK", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run several buildings together.")
    parser.add_argument("--check", action="store_true", help="only check that everything is ready")
    parser.add_argument("--only", default="", help=f"comma-separated: {', '.join(preflight.PORTS)}")
    args = parser.parse_args()
    # colony.toml first: every building started from here inherits what it sets. The environment wins.
    try:
        taken = config.apply()
        named = [kind.strip() for kind in args.only.split(",") if kind.strip()] or config.only() or USUAL
    except ValueError as exc:
        print(exc, flush=True)
        return 1
    if taken:
        print(f"From {config.where().name}: {', '.join(taken)}.", flush=True)
    unknown = [kind for kind in named if kind not in preflight.PORTS]
    if unknown:
        parser.error(f"unknown building: {', '.join(unknown)}")
    chosen = [kind for kind in preflight.PORTS if kind in named]

    print("Checking:", flush=True)
    ready = preflight.report(chosen)
    if args.check:
        return 0 if ready else 1
    if not ready:
        print("Not starting. Fix what is marked NO, then run again.", flush=True)
        return 1

    print(f"Starting {', '.join(chosen)}.", flush=True)
    running = [Running(kind) for kind in chosen]
    if os.environ.get("NULLCOLONY_BACKUP_FOLDER"):
        running.append(Running("backup", [sys.executable, "-u", str(ROOT / "backup.py"), "daily"]))
    else:
        print("No daily backup: [backup] folder is not set in colony.toml. See docs/BACKUPS.md.", flush=True)
    stop_on_signals()
    try:
        for building in running:
            building.start()
        while True:
            time.sleep(1)
            for building in running:
                building.watch()
    except KeyboardInterrupt:
        print("\n[colony] Stopping.", flush=True)
    finally:
        for building in running:
            building.ask_to_stop()
        for building in running:
            building.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
