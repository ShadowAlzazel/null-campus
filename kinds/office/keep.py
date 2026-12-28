"""The office's gate from a shell on its own machine: for an office in a container, with no browser beside it.

Open a shell inside the building (docker compose exec office sh, or fly ssh console) and run:

    python -m kinds.office.keep keys                          the Campus Keys, and who holds them
    python -m kinds.office.keep key Alo                       a new Campus Key for Alo, shown once
    python -m kinds.office.keep revoke b_1a2b3c4d             that key stops working
    python -m kinds.office.keep allow b_1a2b3c4d n_33b8...    that NUMEN account comes in as b_1a2b3c4d, by pass
    python -m kinds.office.keep disallow b_1a2b3c4d           its pass no longer opens the office

It asks for the passphrase each time and keeps nothing. Nothing here works from anywhere else: it calls
localhost, and the gate answers only this machine.
"""

from __future__ import annotations

import getpass
import json
import sys
import urllib.error
import urllib.request

from building import config
from kinds.office.building import Office

ASKS = {
    "keys": (0, "GET", lambda args: "/api/badges", None),
    "key": (1, "POST", lambda args: "/api/badges", lambda args: {"name": args[0]}),
    "revoke": (1, "DELETE", lambda args: f"/api/badges/{args[0]}", None),
    "allow": (2, "POST", lambda args: f"/api/badges/{args[0]}/accounts", lambda args: {"service": "numen", "account": args[1]}),
    "disallow": (1, "DELETE", lambda args: f"/api/badges/{args[0]}/accounts/numen", None),
}


def call(port: int, method: str, path: str, body: dict | None = None, keeper: str = "") -> tuple[int, dict]:
    request = urllib.request.Request(
        f"http://localhost:{port}{path}",
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        method=method,
        headers={"Content-Type": "application/json", "X-Office-Keeper": keeper},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return reply.status, json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def main(argv: list[str], passphrase=getpass.getpass) -> int:
    if not argv or argv[0] not in ASKS or len(argv) - 1 != ASKS[argv[0]][0]:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    _count, method, path, body = ASKS[argv[0]]
    port = Office().port()
    status, opened = call(port, "POST", "/api/gate", {"passphrase": passphrase("Passphrase: ")})
    if status != 200:
        print(opened.get("error", f"The gate said {status}."), file=sys.stderr)
        return 1
    args = argv[1:]
    status, said = call(port, method, path(args), body(args) if body else None, opened["keeper"])
    print(json.dumps(said, indent=2))
    return 0 if status < 400 else 1


if __name__ == "__main__":
    config.apply()
    raise SystemExit(main(sys.argv[1:]))
