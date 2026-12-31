"""NUCA-20: HERE NOW names a guest once, even when their app connects anew without its hotel ID."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from kinds.hotel.network import handle_hotel
from kinds.hotel.store import Store


class HereNowTest(unittest.TestCase):
    def test_a_guest_who_connects_anew_is_listed_once(self):
        with TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "hotel_state.db")
            hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "claude-code"}}}
            for _ in range(3):
                handle_hotel(store, hello, None)
            handle_hotel(store, {**hello, "params": {"clientInfo": {"name": "Almyra"}}}, None)
            lobby_id = store.lobby_id()
            # Each connection without an ID really holds its own seat.
            self.assertEqual(len(store.get(lobby_id).seats), 4)
            shown = store.snapshot()
            lobby = next(floor["lobby"] for floor in shown["floors"] if floor.get("lobby"))
            self.assertEqual([seat["name"] for seat in lobby["seats"]], ["claude-code", "Almyra"])
            # The count is of seats, so a full lobby never looks empty.
            self.assertEqual(lobby["taken"], 4)
            room = next(colony for colony in shown["colonies"] if colony["id"] == lobby_id)
            self.assertEqual([seat["name"] for seat in room["seats"]], ["claude-code", "Almyra"])
            self.assertEqual(room["taken"], 4)
            self.assertEqual([guest["name"] for guest in shown["guests"]], ["claude-code", "Almyra"])
            # The keeper still sees every seat, so each one can be cleared.
            keeper = next(floor["lobby"] for floor in store.keeper()["floors"] if floor.get("lobby"))
            self.assertEqual(len(keeper["seats"]), 4)
