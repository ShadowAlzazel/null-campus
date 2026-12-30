"""Who may use whom: the engine knows no building, the base and the connectors know no kind, and no other repo is imported."""

import ast
from pathlib import Path

MAY_USE = {
    "engine": {"engine"},
    "building": {"building"},
    "connectors": {"connectors"},
    "kinds": {"engine", "building", "connectors", "kinds"},
}
OURS = {"engine", "building", "connectors", "kinds", "nullcolony", "concierge"}


def imported(source: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {name.name.split(".")[0] for name in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            found.add((node.module or "").split(".")[0])
    return found & OURS


def check(root: Path) -> list[str]:
    problems = []
    for layer, allowed in MAY_USE.items():
        for path in sorted((root / layer).rglob("*.py")):
            for module in sorted(imported(path.read_text(encoding="utf-8")) - allowed):
                problems.append(f"{path.relative_to(root)} imports {module}; {layer} may use only {', '.join(sorted(allowed))}")
    return problems
