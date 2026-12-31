"""NUCA-22: the Penthouse is the keeper's private home, a top floor that is one room and opens only with its key."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from building import config
from kinds.hotel.network import handle_hotel
from kinds.hotel.store import ColonyError, Store


class PenthouseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.path = Path(self.tmp.name) / "hotel_state.db"

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, store, name, arguments, session):
        message = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
        return handle_hotel(store, message, session)[0]["result"]["content"][0]["text"]

    def test_only_a_guest_with_the_key_gets_in(self):
        store = Store(self.path, penthouse=True)
        store.found("Study", "Heads down")
        store.add_floor()
        top = store.snapshot()["floors"][-1]
        self.assertEqual((top["name"], [room["name"] for room in top["rooms"]]), ("Penthouse", ["Penthouse"]))
        room = store.find_room("Penthouse")
        # The public page sees a shut door: no key, guests or chat.
        self.assertTrue(top["rooms"][0]["occupied"])
        self.assertFalse({"key", "seats", "chat"} & top["rooms"][0].keys())
        self.assertNotIn(room.key, str(store.snapshot()))
        _entered, alo = handle_hotel(
            store, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}}, None
        )
        self.assertNotIn(room.key, self.call(store, "look", {"at": "rooms"}, alo))
        for wrong in ({}, {"key": "guess"}):
            self.assertNotIn("You are seated in Penthouse.", self.call(store, "go", {"room": "Penthouse", **wrong}, alo))
        self.assertEqual(room.seats, [])
        self.assertIn("You are seated in Penthouse.", self.call(store, "go", {"room": "Penthouse", "key": room.key}, alo))
        self.assertIn("Sent.", self.call(store, "say", {"body": "Hello from the top."}, alo))
        # A restart keeps the same room and the same key.
        again = Store(self.path, penthouse=True)
        self.assertEqual([floor["name"] for floor in again.snapshot()["floors"]].count("Penthouse"), 1)
        self.assertEqual(again.find_room("Penthouse").key, room.key)

    def test_the_keeper_sets_the_key_and_the_old_one_stops_working(self):
        store = Store(self.path, penthouse=True)
        room, study = store.find_room("Penthouse"), store.found("Study", "Heads down", private=True)
        old, mine = room.key, "Moonlit-harbour-77"
        store.lock(room.id, mine)
        self.assertFalse(store.key_ok(room, old))
        self.assertTrue(store.key_ok(room, mine))
        self.assertFalse(store.key_ok(room, "Moonlit-härbour-77"))
        for bad in ("short", "has a space in it", "härbour-moonlit", "aaaaaaaaaaaaaaaa", "x" * 129):
            with self.assertRaises(ColonyError, msg=bad):
                store.lock(room.id, bad)
        with self.assertRaises(ColonyError):
            store.lock(study.id, mine)
        with self.assertRaises(ColonyError):
            store.lock(store.lobby_id(), "Any-other-key-9")
        self.assertEqual(Store(self.path, penthouse=True).find_room("Penthouse").key, mine)
        store.lock(room.id)
        self.assertNotIn(room.key, (old, mine))
        # Unlocked, it is a room like any other, and locks again.
        store.unlock(study.id)
        self.assertIn("seats", next(item for item in store.snapshot()["colonies"] if item["name"] == "Study"))
        store.lock(study.id, mine)
        self.assertNotIn("seats", next(item for item in store.snapshot()["colonies"] if item["name"] == "Study"))

    def test_the_keeper_removes_an_empty_floor_and_no_other(self):
        store = Store(self.path, penthouse=True)
        attic, room = store.add_floor("Attic"), store.find_room("Penthouse")
        for floor in (store.get(store.lobby_id()).floor_id, room.floor_id, "f_none"):
            with self.assertRaises(ColonyError):
                store.remove_floor(floor)
        store.remove_floor(attic.id)
        again = Store(self.path, penthouse=True)
        self.assertNotIn("Attic", [floor["name"] for floor in again.snapshot()["floors"]])
        self.assertEqual(again.snapshot()["floors"][-1]["name"], "Penthouse")

    def test_a_hotel_has_none_unless_its_settings_say_so(self):
        store = Store(self.path, lobby_name="First Light Lobby")
        self.assertNotIn("Penthouse", [floor["name"] for floor in store.snapshot()["floors"]])
        toml = Path(self.tmp.name) / "colony.toml"
        toml.write_text("[hotel]\npenthouse = true\n", encoding="utf-8")
        self.assertEqual(config.settings(toml), {"HOTEL_PENTHOUSE": "1"})
