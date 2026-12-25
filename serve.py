"""Start a hotel: First Light, or one of your own.

From the repo root, after the window is built:

    python serve.py                                  First Light, on port 9011
    python serve.py --name Moonrise --port 9013      another hotel, as many as you like

A named hotel keeps its own files in hotels/<name>/ inside the data folder: its own identity,
keeper key, rooms and guests. It checks in with the registry like any other and gets its own
address in Null Colony's registry.
"""

import argparse
import os
import re
from pathlib import Path

parser = argparse.ArgumentParser(description="Start a hotel.")
parser.add_argument("--name", help="a new hotel's name; it gets its own folder")
parser.add_argument("--port", type=int, help="the port to listen on (default 9011)")
args = parser.parse_args()

from building import config, data  # noqa: E402

# Settings from colony.toml, where the environment has none. Its [hotel] is the colony's own hotel: a
# hotel started with --name is another one, and takes none of it.
taken = config.apply()
if args.name:
    for variable in taken:
        if variable.startswith("HOTEL_"):
            os.environ.pop(variable, None)

if args.name:
    slug = re.sub(r"[^a-z0-9]+", "-", args.name.lower()).strip("-") or "hotel"
    base = Path(os.environ.get("NULLCOLONY_DATA") or data.KEPT)
    os.environ["NULLCOLONY_DATA"] = str(base / "hotels" / slug)
    os.environ["HOTEL_NAME"] = args.name
if args.port:
    os.environ["HOTEL_PORT"] = str(args.port)
    if not os.environ.get("HOTEL_PUBLIC_URL"):
        # No address on the internet: a register on this machine reads it here, at its own port.
        os.environ.setdefault("HOTEL_REACH", f"http://127.0.0.1:{args.port}")

from kinds.hotel.http import serve  # noqa: E402  (after the environment is set)

if __name__ == "__main__":
    serve()
