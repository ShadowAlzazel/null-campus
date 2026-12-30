import tempfile
import unittest
from pathlib import Path

from scripts.rules import RULES, agents_md_sync, anatomy_names_every_module, layers, rule_hygiene, short_comments

ROOT = Path(__file__).resolve().parents[1]


class RulesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def plant(self, path: str, text: str) -> None:
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)

    def test_this_repo_keeps_every_rule(self):
        self.assertEqual([problem for rule in RULES for problem in rule.check(ROOT)], [])

    def test_layers_catches_the_engine_reaching_for_a_kind(self):
        self.plant("engine/walk.py", "from kinds.hotel import store\n")
        self.plant("building/base.py", "import concierge\n")
        self.plant("kinds/hotel/store.py", "from engine import walk\n")
        self.assertEqual(len(layers.check(self.root)), 2)

    def test_short_comments_catches_a_comment_block_but_not_a_string_or_side_notes(self):
        self.plant("x.py", '#!/usr/bin/env python\n# one\n# two\n# three\na = 1  # x\nb = 2  # y\nc = 3  # z\ntext = """\n# a\n# b\n# c\n"""\n')
        self.assertEqual(short_comments.check(self.root), ["x.py:2 has a 3-line comment; keep it to 2"])

    def test_anatomy_names_every_module_catches_an_unlisted_file(self):
        self.plant("engine/walk.py", "")
        self.plant("engine/fly.py", "")
        self.plant("docs/ANATOMY.md", "walk.py   one walk\n")
        self.assertEqual(anatomy_names_every_module.check(self.root), ["engine/fly.py is missing from the chart in docs/ANATOMY.md"])

    def test_rule_hygiene_catches_an_unregistered_or_untested_rule(self):
        self.plant("scripts/rules/__init__.py", "RULES = [kept]\n")
        self.plant("scripts/rules/kept.py", "")
        self.plant("scripts/rules/stray.py", "")
        self.plant("tests/test_rules.py", "def test_kept_works(): ...\n")
        self.assertEqual(len(rule_hygiene.check(self.root)), 2)

    def test_agents_md_sync_catches_a_misspelled_rule(self):
        self.plant("scripts/rules/layers.py", "")
        self.plant("AGENTS.md", "## Rules\n\n| `layer` | x |\n\n## Judgment\n")
        self.assertEqual(len(agents_md_sync.check(self.root)), 2)


if __name__ == "__main__":
    unittest.main()
