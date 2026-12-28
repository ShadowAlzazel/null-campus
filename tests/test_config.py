"""colony.toml: settings in one file, the environment still winning."""

import builtins
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from building import config
from kinds.preflight import PORTS

SAMPLE = '''
# The colony's settings.
[colony]
only = ["hotel", "exchange"]   # what colony.py starts
data = "kept"

[register]
url = "https://nullcolony.net"
port = 9020

[hotel]
public_url = "https://home.example.net/b/hotel"
listed = false
'''


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / "colony.toml"
        self.file.write_text(SAMPLE, encoding="utf-8")

    def test_settings_become_environment_variables(self):
        found = config.settings(self.file)
        self.assertEqual(found["REGISTER_URL"], "https://nullcolony.net")
        self.assertEqual(found["REGISTER_PORT"], "9020")
        self.assertEqual(found["HOTEL_PUBLIC_URL"], "https://home.example.net/b/hotel")
        self.assertEqual(found["HOTEL_LISTED"], "0")
        # A relative data folder is beside the file.
        self.assertEqual(found["NULLCOLONY_DATA"], str((Path(self.tmp.name) / "kept").resolve()))
        self.assertEqual(config.only(self.file), ["hotel", "exchange"])

    def test_the_file_can_say_which_proxy_to_trust(self):
        self.file.write_text('[colony]\ntrust_proxy = "loopback"\n', encoding="utf-8")
        self.assertEqual(config.settings(self.file), {"NULLCOLONY_TRUST_PROXY": "loopback"})

    def test_the_environment_wins(self):
        with mock.patch.dict(os.environ, {"REGISTER_URL": "none"}, clear=False):
            for name in ("HOTEL_PUBLIC_URL", "HOTEL_LISTED", "REGISTER_PORT", "NULLCOLONY_DATA"):
                os.environ.pop(name, None)
            taken = config.apply(self.file)
            self.assertEqual(os.environ["REGISTER_URL"], "none")
            self.assertNotIn("REGISTER_URL", taken)
            self.assertEqual(os.environ["HOTEL_LISTED"], "0")

    def test_python_3_10_reads_it_too(self):
        real = builtins.__import__

        def without_tomllib(name, *args, **kwargs):
            if name == "tomllib":
                raise ImportError(name)
            return real(name, *args, **kwargs)

        with_tomllib = config._parse(SAMPLE)
        with mock.patch.object(builtins, "__import__", without_tomllib):
            parsed = config._parse(SAMPLE)
        self.assertEqual(parsed, with_tomllib)
        self.assertEqual(parsed, {"colony": {"only": ["hotel", "exchange"], "data": "kept"},
                                  "register": {"url": "https://nullcolony.net", "port": 9020},
                                  "hotel": {"public_url": "https://home.example.net/b/hotel", "listed": False}})

    def test_a_mistake_is_named(self):
        self.file.write_text("[hotel]\npublic_ulr = \"https://x\"\n", encoding="utf-8")
        with self.assertRaises(config.ConfigError) as caught:
            config.settings(self.file)
        self.assertIn("public_ulr", str(caught.exception))
        self.file.write_text("[hotels]\n", encoding="utf-8")
        with self.assertRaises(config.ConfigError):
            config.settings(self.file)

    def test_no_file_changes_nothing(self):
        self.assertEqual(config.settings(Path(self.tmp.name) / "missing.toml"), {})

    def test_every_file_handed_out_is_read_and_starts_only_real_buildings(self):
        root = Path(__file__).resolve().parents[1]
        for handed in [root / "colony.example.toml", *sorted((root / "templates").glob("*/colony.toml"))]:
            with self.subTest(handed.relative_to(root).as_posix()):
                config.settings(handed)
                self.assertTrue(set(config.only(handed)) <= set(PORTS))


if __name__ == "__main__":
    unittest.main()
