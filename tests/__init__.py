"""Tests never touch a real building: kept files go to a folder of their own, and nothing checks in anywhere."""

import atexit
import os
import tempfile

_kept = tempfile.TemporaryDirectory()
atexit.register(_kept.cleanup)
os.environ["NULLCOLONY_DATA"] = _kept.name
os.environ["REGISTER_URL"] = "none"
