"""The rules table in AGENTS.md names exactly the rules that exist."""

import re
from pathlib import Path


def table_rules(text: str) -> set[str]:
    section = text.split("## Rules", 1)[1].split("\n## ", 1)[0] if "## Rules" in text else ""
    return set(re.findall(r"^\| `([a-z_]+)` \|", section, re.MULTILINE))


def check(root: Path) -> list[str]:
    agents = root / "AGENTS.md"
    listed = table_rules(agents.read_text(encoding="utf-8")) if agents.exists() else set()
    files = {path.stem for path in (root / "scripts/rules").glob("*.py") if path.stem != "__init__"}
    problems = [f"AGENTS.md lists {name}, but scripts/rules/{name}.py does not exist" for name in sorted(listed - files)]
    problems += [f"scripts/rules/{name}.py is missing from the rules table in AGENTS.md" for name in sorted(files - listed)]
    return problems
