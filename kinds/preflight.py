"""Before the buildings start: is everything they need here, and is every port free?

Each check says what it found, and what to do when something is wrong.
"""

from __future__ import annotations

import importlib.util
import os
import socket
import sys
from pathlib import Path

from building import data, pnp
from building.listen import _Server, claim, open_to_all
from kinds.hotel import rooms

ROOT = Path(__file__).resolve().parents[1]

# The port each kind listens on when nothing says otherwise, in starting order.
PORTS = {"hotel": 9011, "office": 9012, "exchange": 9014, "workshop": 9015, "guild": 9016}

# What a web server in front may pass on to each kind: what agents, the window and the register need.
# Keeper routes are never here.
SIGN_IN = ["/numen/mcp", "/.well-known/oauth-protected-resource"]
BOARD = ["/mcp", "/api/summary", "/feed.json", "/credits.json", "/i/*"]
PUBLIC = {
    "hotel": ["/mcp", "/api/state", "/api/plan", "/api/enter", "/api/colonies/*/chat", *SIGN_IN],
    "office": ["/mcp", "/api/door", "/hooks/github"],
    "exchange": BOARD,
    "workshop": BOARD,
    "guild": ["/mcp", "/api/summary", "/quests.json", "/credits.json", "/q/*", "/api/poster/*"],
}


def port(kind: str) -> int:
    return int(os.environ.get(f"{kind.upper()}_PORT") or PORTS[kind])


def is_free(number: int, local: bool) -> bool:
    """Free on every address the building will take, and on 127.0.0.1 itself: a program that holds
    only 127.0.0.1 would otherwise answer everything sent there, a proxy's requests included."""
    for address in ("127.0.0.1",) if local else ("0.0.0.0", "127.0.0.1"):
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # Bind as the buildings do. Where reuse is allowed, a port still closing from the
            # last run is free; a program listening on it is not.
            if _Server.allow_reuse_address:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            claim(probe)
            probe.bind((address, number))
        except OSError:
            return False
        finally:
            probe.close()
    return True


def _who_holds(number: int) -> str:
    if os.name == "nt":
        return f"See what holds it: netstat -ano | findstr :{number}, then tasklist /FI \"PID eq <pid>\"."
    return f"See what holds it: lsof -i :{number}"


def checks(kinds: list[str]) -> list[tuple[bool, str]]:
    """(passed, what was found) for each check."""
    found = []
    new_enough = sys.version_info >= (3, 10)
    found.append((new_enough, f"Python {sys.version.split()[0]}" + ("" if new_enough else ": 3.10 or newer is needed.")))
    has = importlib.util.find_spec("cryptography") is not None
    found.append((has, "cryptography is installed" if has else "cryptography is missing. Run: pip install -r requirements.txt"))
    if "hotel" in kinds:
        try:
            named = rooms.read(os.environ.get("HOTEL_ROOMS", ""))
            found += [(True, f"colony.toml names {len(named)} of the hotel's rooms")] if named else []
        except ValueError as exc:
            found.append((False, str(exc)))
        built = (ROOT / "window" / "dist" / "index.html").is_file()
        found.append((built, "The window is built" if built else
                      "The window is not built. Run: npm ci --prefix window && npm run build --prefix window"))
    folder = data.folder()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".write-check"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        found.append((True, f"Kept files go in {folder}"))
    except OSError as exc:
        found.append((False, f"Cannot write kept files in {folder}: {exc}. Set NULLCOLONY_DATA to a folder you own."))
    if pnp.on():
        held = len(list(pnp.pads(folder).rglob("*.pad"))) if pnp.pads(folder).is_dir() else 0
        found.append((True, "The P = NP switch is ON: ownership is decided only on this machine, or with a one-time pad"
                            f" ({held} here), and no NUMEN pass is believed"))
    if "office" in kinds:
        found.append((True, "The office is built; open its gate after each start" if (folder / "office.vault").exists()
                      else "The office will be built the first time its gate is opened"))
    for kind in kinds:
        number, local = port(kind), not open_to_all()
        free = is_free(number, local)
        where = "this machine only" if local else "all addresses"
        found.append((free, f"{kind} port {number} is free ({where})" if free
                      else f"{kind} port {number} is taken by another program. {_who_holds(number)}"))
    return found


def report(kinds: list[str]) -> bool:
    passed = True
    for ok, said in checks(kinds):
        print(f"  {'ok ' if ok else 'NO '} {said}", flush=True)
        passed = passed and ok
    return passed
