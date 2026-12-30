"""A comment says only what the code can't, in two lines at most. Longer reasons go in docs/."""

import io
import tokenize
from pathlib import Path

LIMIT = 2
SKIP = {"window", "proofs", ".venv", "venv", "kept"}


def comment_runs(source: str) -> list[tuple[int, int]]:
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    lines = {token.start[0] for token in tokens if token.type == tokenize.COMMENT and token.line.lstrip().startswith("#")}
    lines -= {1} if source.startswith("#!") else set()
    runs, start, last = [], None, None
    for number in sorted(lines):
        if start is None or number != last + 1:
            if start is not None:
                runs.append((start, last - start + 1))
            start = number
        last = number
    if start is not None:
        runs.append((start, last - start + 1))
    return runs


def check(root: Path) -> list[str]:
    problems = []
    for path in sorted(root.rglob("*.py")):
        if SKIP & set(path.relative_to(root).parts):
            continue
        for start, length in comment_runs(path.read_text(encoding="utf-8")):
            if length > LIMIT:
                problems.append(f"{path.relative_to(root)}:{start} has a {length}-line comment; keep it to {LIMIT}")
    return problems
