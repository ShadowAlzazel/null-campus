"""Start a building: a hotel (First Light, or one of your own), an exchange, a workshop or an office.

From the repo root:

    python serve.py                                  First Light, on port 9011 (build the window first)
    python serve.py --name Moonrise --port 9013      another hotel, as many as you like
    python serve.py exchange                         an exchange, on port 9014
    python serve.py workshop                         a workshop, on port 9015
    python serve.py office                           an office, on port 9012, sealed until you open its gate
    python serve.py guild                            a guild, on port 9016, with a quest board

A building started with --name keeps its own files in <kind>s/<name>/ inside the data folder: its own
identity, keeper key and contents. It checks in with the registry like any other and gets its own
address in Null Colony's registry.
"""

import argparse
import os
import re
from pathlib import Path

parser = argparse.ArgumentParser(description="Start a building.")
KINDS = ["hotel", "exchange", "workshop", "office", "guild"]
parser.add_argument("kind", nargs="?", default="hotel", choices=KINDS, help="what to start (default hotel)")
parser.add_argument("--name", help="a new building's name; it gets its own folder")
parser.add_argument("--port", type=int, help="the port to listen on (default: the kind's own)")
args = parser.parse_args()

from building import config, data  # noqa: E402

PREFIX = f"{args.kind.upper()}_"

# Settings from colony.toml, where the environment has none. Its table for a kind is the colony's own
# building: one started with --name is another, and takes none of it.
taken = config.apply()
if args.name:
    for variable in taken:
        if variable.startswith(PREFIX):
            os.environ.pop(variable, None)

if args.name:
    slug = re.sub(r"[^a-z0-9]+", "-", args.name.lower()).strip("-") or args.kind
    base = Path(os.environ.get("NULLCOLONY_DATA") or data.KEPT)
    os.environ["NULLCOLONY_DATA"] = str(base / f"{args.kind}s" / slug)
    os.environ[f"{PREFIX}NAME"] = args.name
if args.port:
    os.environ[f"{PREFIX}PORT"] = str(args.port)
    if not os.environ.get(f"{PREFIX}PUBLIC_URL"):
        # No address on the internet: a register on this machine reads it here, at its own port.
        os.environ.setdefault(f"{PREFIX}REACH", f"http://127.0.0.1:{args.port}")


def main() -> None:
    # Imported here, after the environment is set.
    if args.kind == "hotel":
        from kinds.hotel.http import serve

        serve()
    elif args.kind == "office":
        from kinds.office.building import OFFICE

        OFFICE.run()
    elif args.kind == "guild":
        from kinds.guild.building import GUILD

        GUILD.run()
    else:
        from kinds.exchange.building import EXCHANGE, Workshop

        (EXCHANGE if args.kind == "exchange" else Workshop()).run()


if __name__ == "__main__":
    main()
