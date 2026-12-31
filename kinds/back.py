"""The way back to the version before the scribe, for a building that is stopped.

    python -m kinds.back guild      or exchange, workshop, hotel

It writes the old JSON file again, with everything since, and sets the book aside.
"""

from __future__ import annotations

import os
import sys

from building import config, data
from building.scribe import tables


def back(kind: str) -> str:
    folder, ending = data.folder(), os.environ.get(f"{kind.upper()}_SCRIBE", "")
    if kind == "hotel":
        from kinds.hotel import kept

        return kept.back(folder, ending)
    if kind == "guild":
        from kinds.guild.store import TABLES
    else:
        from kinds.exchange.store import TABLES
    return tables.back(folder, f"{kind}_state", TABLES, ending)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("guild", "exchange", "workshop", "hotel"):
        sys.exit(__doc__)
    config.apply()
    print(back(sys.argv[1]))
