"""The keeper's desk from a shell on the building's own machine.

A building in the cloud has no browser on its machine, and its desk opens only to requests made there.
So the keeper opens a shell inside it (on Fly.io, fly ssh console) and asks the desk from there, with
the keeper key the building keeps in its own files:

    python -m kinds.exchange.keep workshop GET /api/keeper/state
    python -m kinds.exchange.keep workshop POST /api/keeper/reviewers '{"name": "Alo"}'
    python -m kinds.exchange.keep workshop POST /api/keeper/policy '{"post": "reviewers"}'
    python -m kinds.exchange.keep workshop POST /api/keeper/items/i_3fa9c1/withdraw
    python -m kinds.exchange.keep guild POST /api/keeper/posters '{"name": "My Concierge"}'

Nothing here works from anywhere else: it calls localhost, and the desk answers only this machine.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

from building import config
from kinds.exchange.building import Exchange, Workshop
from kinds.guild.building import Guild

BOARDS = {"exchange": Exchange, "workshop": Workshop, "guild": Guild}


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4) or argv[0] not in BOARDS or argv[1] not in ("GET", "POST"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    kind, method, path = argv[:3]
    building = BOARDS[kind]()
    body = argv[3].encode("utf-8") if len(argv) == 4 else (b"{}" if method == "POST" else None)
    request = urllib.request.Request(
        f"http://localhost:{building.port()}{path}", data=body, method=method,
        headers={"X-Exchange-Keeper": building.identity()["keeper"], "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            status, raw = reply.status, reply.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    try:
        print(json.dumps(json.loads(raw or b"{}"), indent=2))
    except ValueError:
        print(raw.decode("utf-8", "replace"))
    return 0 if status < 400 else 1


if __name__ == "__main__":
    config.apply()
    raise SystemExit(main(sys.argv[1:]))
