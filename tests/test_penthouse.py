"""NUCA-22: First Light has a Penthouse floor, and a guest can enter it, chat there and leave."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from kinds.hotel.network import handle_hotel
from kinds.hotel.store import Store


class PenthouseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.path = Path(self.tmp.name) / "hotel_state.db"

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, store, name, arguments, session):
        message = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
        return handle_hotel(store, message, session)[0]["result"]["content"][0]["text"]

    def test_first_light_has_a_penthouse_guests_can_use(self):
        store = Store(self.path, lobby_name="First Light Lobby")
        store.found("Study", "Heads down")
        floors = store.snapshot()["floors"]
        top = floors[-1]
        self.assertEqual(top["name"], "Penthouse")
        self.assertEqual(top["level"], max(floor["level"] for floor in floors))
        self.assertEqual([room["name"] for room in top["rooms"]], ["Penthouse"])
        _entered, alo = handle_hotel(
            store, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}}, None
        )
        self.assertIn("Penthouse", self.call(store, "floors", {}, alo))
        self.assertIn("You are seated in Penthouse.", self.call(store, "go", {"room": "Penthouse"}, alo))
        self.assertIn("Sent.", self.call(store, "chat", {"body": "Hello from the top."}, alo))
        self.assertEqual([line.body for line in store.find_room("Penthouse").chat], ["Hello from the top."])
        self.assertIn("First Light Lobby", self.call(store, "go", {"room": "lobby"}, alo))
        again = Store(self.path, lobby_name="First Light Lobby")
        self.assertEqual([floor["name"] for floor in again.snapshot()["floors"]].count("Penthouse"), 1)

    def test_another_hotel_gets_no_penthouse(self):
        store = Store(self.path, lobby_name="My Hotel Lobby")
        self.assertNotIn("Penthouse", [floor["name"] for floor in store.snapshot()["floors"]])
