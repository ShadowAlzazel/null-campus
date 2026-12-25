"""The keeper's keychain, on the keeper's own machine. Nothing here sends the key anywhere.

    python keeper.py new workshop          make a keeper key: the key for your notes, the public half for the building
    python keeper.py public                the public half of a key you have (paste it when asked)

    python keeper.py https://fang-and-fox.fly.dev GET /api/keeper/state
    python keeper.py https://fang-and-fox.fly.dev POST /api/keeper/reviewers name=Alo
    python keeper.py https://fang-and-fox.fly.dev POST /api/keeper/policy post=reviewers
    python keeper.py https://fang-and-fox.fly.dev POST /api/keeper/items/i_3fa9c1/withdraw
    python keeper.py https://fang-and-fox.fly.dev DELETE /api/keeper/reviewers/r_6291eac6

A body is name=value pairs (any shell keeps them whole), or one JSON object: '{"name": "Alo"}'.

Paste the key when asked (it is not shown), or set NULLCOLONY_KEEPER_KEY for one command. Each request
is signed here with the key; the building checks it with the public half it was given. The key never
leaves this machine.
"""

from __future__ import annotations

import getpass
import json
import os
import sys
import urllib.error
import urllib.request

from building import keychain

PREFIXES = {"workshop": "WORKSHOP", "exchange": "EXCHANGE"}


def ask_key() -> str:
    key = os.environ.get("NULLCOLONY_KEEPER_KEY") or getpass.getpass("Keeper key (paste it; it is not shown): ")
    return key.strip()


def new(kind: str) -> int:
    if kind not in PREFIXES:
        print(f"Which building? {' or '.join(PREFIXES)}: python keeper.py new workshop", file=sys.stderr)
        return 2
    key, public = keychain.new()
    print(f"""A keeper key, made here. Nothing was sent anywhere.

Keep this in your notes. It is the key: whoever has it keeps the building.

    {key}

Give the building this. It is not a secret.

    {PREFIXES[kind]}_KEEPER_PUBLIC = "{public}"
""")
    return 0


def public() -> int:
    try:
        print(keychain.public_of(ask_key()))
    except (keychain.KeychainError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


def read(url: str, headers: dict | None = None, method: str = "GET", body: bytes | None = None) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, method=method,
                                     headers={"Content-Type": "application/json", "Accept": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def body_of(given: list[str]) -> str | None:
    """The request body: one JSON object as written, or name=value pairs made into one."""
    if not given:
        return None
    if len(given) == 1 and given[0].lstrip().startswith("{"):
        return given[0]
    pairs = {}
    for part in given:
        name, sep, value = part.partition("=")
        if not sep or not name:
            raise ValueError(f"Write the body as name=value: {part!r} is not.")
        pairs[name] = value
    return json.dumps(pairs)


def keep(base: str, method: str, path: str, raw: str | None) -> int:
    base = base.rstrip("/")
    if not base.startswith("https://") and base.split("/")[2].split(":")[0] not in ("localhost", "127.0.0.1"):
        print("Keep a building at its HTTPS address.", file=sys.stderr)
        return 2
    if method not in ("GET", "POST", "DELETE") or not path.startswith("/api/keeper/"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    status, said = read(f"{base}/api/summary")
    try:
        summary = json.loads(said)
        building_id = summary["id"]
    except (ValueError, KeyError, TypeError):
        print(f"{base} did not say which building it is (HTTP {status}).", file=sys.stderr)
        return 1
    body = raw.encode("utf-8") if raw is not None else (b"{}" if method == "POST" else b"")
    try:
        signed = keychain.sign(ask_key(), building_id, method, path, body)
    except (keychain.KeychainError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    status, said = read(f"{base}{path}", signed, method, body or None)
    try:
        print(json.dumps(json.loads(said or b"{}"), indent=2))
    except ValueError:
        print(said.decode("utf-8", "replace") or f"HTTP {status}")
    if status == 404:
        print(f"{summary.get('name', 'The building')} did not take it: it may have no public half for this key, "
              "or the key is not its keeper's.", file=sys.stderr)
    return 0 if status < 400 else 1


def main(argv: list[str]) -> int:
    if argv[:1] == ["new"] and len(argv) <= 2:
        return new(argv[1] if len(argv) == 2 else "workshop")
    if argv == ["public"]:
        return public()
    if len(argv) >= 3 and "://" in argv[0]:
        try:
            raw = body_of(argv[3:])
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 2
        return keep(argv[0], argv[1].upper(), argv[2], raw)
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
