"""Who may use whom: the engine knows no building, the base and the connectors know no kind, and no other repo is imported."""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAY_USE = {"engine": {"engine"}, "building": {"building"}, "connectors": {"connectors"},
           "kinds": {"engine", "building", "connectors", "kinds"}}
OURS = {"engine", "building", "connectors", "kinds", "nullcolony", "concierge"}


def imported(file: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {name.name.split(".")[0] for name in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add((node.module or "").split(".")[0])
    return found & OURS


class LayersTest(unittest.TestCase):
    def test_each_layer_uses_only_those_below_it(self):
        for layer, allowed in MAY_USE.items():
            files = list((ROOT / layer).rglob("*.py"))
            self.assertTrue(files)
            for file in files:
                self.assertLessEqual(imported(file), allowed, file.relative_to(ROOT))


if __name__ == "__main__":
    unittest.main()
