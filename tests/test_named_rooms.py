"""Rooms named in colony.toml: they stand as the file says, and the window keeps the rest."""

import builtins
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from building import config
from kinds.hotel import rooms
from kinds.hotel.store import ColonyError, Store

FILE = """
[hotel]
name = "First Light"

[hotel.rooms.study]
about = "A bright window."
seats = 4

[hotel.rooms.attic]
name = "The Attic"
floor = 4
locked = true

[hotel.rooms.nook]
near = "study"
"""


class NamedRoomsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "hotel_state.db"

    def written(self, text=FILE):
        toml = Path(self.tmp.name) / "colony.toml"
        toml.write_text(text, encoding="utf-8")
        return rooms.read(config.settings(toml).get("HOTEL_ROOMS", ""))

    def hotel(self, text=FILE, **settings):
        return Store(self.path, rooms=self.written(text), **settings)

    def test_the_rooms_stand_as_written_and_a_restart_makes_no_second_one(self):
        store = self.hotel()
        study, attic, nook = (store.find_room(name) for name in ("study", "The Attic", "nook"))
        self.assertEqual((study.name, study.intent, study.capacity, study.private), ("Study", "A bright window.", 4, False))
        self.assertEqual((store.level_of(attic.id), attic.private, attic.doors["who"]), (4, True, False))
        plan = store.plan()
        self.assertIn({"from": study.id, "to": nook.id, "kind": "hall", "seconds": 6}, plan["paths"])
        self.assertNotIn(attic.key, json.dumps(plan))
        self.assertEqual([room["name"] for room in plan["rooms"] if room["locked"]], ["The Attic"])

        again = self.hotel()
        self.assertEqual(set(again.colonies), set(store.colonies))
        self.assertEqual(again.find_room("attic").key, attic.key)
        self.assertEqual(again.plan(), plan)

    def test_a_room_made_in_the_window_is_taken_up_with_all_that_was_said(self):
        store = Store(self.path)
        study = store.found("Study", "Old words.", capacity=8)
        store.say(study.id, "Keep this.", "Alo", guest=False)
        store.found("Garden", "")
        store = self.hotel()
        self.assertEqual(store.find_room("study").id, study.id)
        self.assertEqual((store.get(study.id).intent, store.get(study.id).capacity), ("A bright window.", 4))
        self.assertEqual([line.body for line in store.get(study.id).chat], ["Keep this."])
        self.assertTrue(store.find_room("Garden"))

    def test_the_window_changes_only_what_the_file_does_not_say(self):
        store = self.hotel()
        study, attic = store.find_room("study"), store.find_room("attic")
        store.update(study.id, name="Reading Room", intent="A bright window.", capacity=4)
        for refused in (lambda: store.update(study.id, capacity=5), lambda: store.unlock(attic.id), lambda: store.dissolve(study.id)):
            with self.assertRaisesRegex(ColonyError, r"colony\.toml"):
                refused()
        store.lock(attic.id, "a-key-of-my-own")
        again = self.hotel()
        self.assertEqual((again.get(study.id).name, again.get(attic.id).key), ("Reading Room", "a-key-of-my-own"))

        # Out of the file, a room and its words stay, and the window may do anything with it.
        without = self.hotel("[hotel]\n")
        without.unlock(attic.id)
        without.dissolve(study.id)

    def test_the_penthouse_stays_on_top(self):
        store = Store(self.path, penthouse=True)
        self.assertEqual(store.level_of(store.find_room("Penthouse").id), 3)
        store = self.hotel(penthouse=True)
        self.assertEqual(store.level_of(store.find_room("Penthouse").id), 5)
        self.assertEqual(sorted(floor.level for floor in store.floors.values()), [1, 2, 4, 5])

    def test_a_room_that_cannot_stand_is_refused_with_what_to_fix(self):
        for text, why in (("[hotel.rooms.lobby]\n", "always there"), ("[hotel.rooms.a]\nfloor = 1\n", "from 2"),
                          ("[hotel.rooms.a]\nnear = \"b\"\n", "not a room"), ("[hotel.rooms.a]\nkey = \"x\"\n", "not a setting"),
                          ("[hotel.rooms.a]\nlocked = \"yes\"\n", "not written right"), ("[hotel.rooms.My_Room]\n", "my-room"),
                          ("[hotel.rooms.a]\nnear = \"b\"\n[hotel.rooms.b]\nnear = \"a\"\n", "circle")):
            with self.assertRaisesRegex(ValueError, why):
                self.written(text)

    def test_python_3_10_reads_the_rooms_too(self):
        real = builtins.__import__

        def without_tomllib(name, *args, **kwargs):
            if name == "tomllib":
                raise ImportError(name)
            return real(name, *args, **kwargs)

        whole = self.written()
        with mock.patch.dict(os.environ), mock.patch("builtins.__import__", without_tomllib):
            self.assertEqual(self.written(), whole)


if __name__ == "__main__":
    unittest.main()
