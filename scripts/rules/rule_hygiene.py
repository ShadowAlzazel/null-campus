"""Every rule file is in the registry and has its own test in tests/test_rules.py, named test_<rule>_..."""

import re
from pathlib import Path


def check(root: Path) -> list[str]:
    folder = root / "scripts/rules"
    files = sorted(path.stem for path in folder.glob("*.py") if path.stem != "__init__")
    registry = (folder / "__init__.py").read_text(encoding="utf-8")
    found = re.findall(r"RULES = \[([^\]]*)\]", registry)
    registered = set(found[0].replace(",", " ").split()) if found else set()
    tests_file = root / "tests/test_rules.py"
    tests = tests_file.read_text(encoding="utf-8") if tests_file.exists() else ""
    problems = [f"scripts/rules/{name}.py is not in RULES in scripts/rules/__init__.py" for name in files if name not in registered]
    problems += [f"scripts/rules/{name}.py has no test_{name}_... in tests/test_rules.py" for name in files if f"def test_{name}_" not in tests]
    return problems
