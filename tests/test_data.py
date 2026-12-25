"""Kept files: where they live, and that the hotel never loses its identity to a half-written file."""

import json
import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from building import data
from kinds.hotel.building import HOTEL


class DataTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"NULLCOLONY_DATA": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        HOTEL.forget()
        self.addCleanup(HOTEL.forget)

    def test_the_hotel_keeps_one_identity_under_load(self):
        first = HOTEL.identity()
        seen = set()
        stop = threading.Event()

        def hammer():
            while not stop.is_set():
                seen.add(HOTEL.identity()["id"])
                HOTEL.rename(first["name"])

        threads = [threading.Thread(target=hammer) for _ in range(4)]
        for thread in threads:
            thread.start()
        stop.wait(1)
        stop.set()
        for thread in threads:
            thread.join()
        self.assertEqual(seen, {first["id"]})
        on_disk = json.loads((Path(self.tmp.name) / "hotel.json").read_text())
        self.assertEqual((on_disk["id"], on_disk["keeper"]), (first["id"], first["keeper"]))

    def test_an_unreadable_identity_is_not_replaced(self):
        (Path(self.tmp.name) / "hotel.json").write_text("{not json")
        with self.assertRaises(RuntimeError):
            HOTEL.identity()
        self.assertEqual((Path(self.tmp.name) / "hotel.json").read_text(), "{not json")

    def test_a_new_folder_starts_empty(self):
        self.assertFalse(data.path("state.json").exists())
        with mock.patch.dict(os.environ):
            del os.environ["NULLCOLONY_DATA"]
            self.assertEqual(data.folder(), data.KEPT)


if __name__ == "__main__":
    unittest.main()
