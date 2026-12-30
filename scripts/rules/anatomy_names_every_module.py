"""docs/ANATOMY.md names every module, so the chart never drifts from the code."""

from pathlib import Path

FOLDERS = ("engine", "building", "kinds", "connectors")


def check(root: Path) -> list[str]:
    anatomy = root / "docs/ANATOMY.md"
    chart = anatomy.read_text(encoding="utf-8") if anatomy.exists() else ""
    return [
        f"{path.relative_to(root)} is missing from the chart in docs/ANATOMY.md"
        for folder in FOLDERS
        for path in sorted((root / folder).rglob("*.py"))
        if path.name != "__init__.py" and path.name not in chart
    ]
