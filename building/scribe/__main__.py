"""The scribe from a shell. Copying reads the source and never changes it."""

import sys
from pathlib import Path

from building import scribe

if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "copy":
        sys.exit(f"python -m building.scribe copy FROM TO, where each ends in {' or '.join(scribe.FORMATS)}")
    source, target = Path(sys.argv[2]), Path(sys.argv[3])
    try:
        records, lines = scribe.copy(source, target)
    except scribe.ScribeError as exc:
        sys.exit(str(exc))
    print(f"{target} holds {records} records and {lines} lines, as {source} does.")
