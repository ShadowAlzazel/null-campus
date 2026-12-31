"""Process rules, without the socket."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from kinds.hotel.model import Note
from kinds.hotel.network import handle, handle_hotel
from kinds.hotel.store import ColonyError, Store
from tests.test_doors import refusal


class ColonyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "hotel_state.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_unique_endpoint_and_doors(self):
        first = self.store.found("First Light", "A room for arrivals")
        second = self.store.found("First Light", "Another room")
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(first.public()["endpoint"], "/mcp")
        self.assertEqual(second.public()["endpoint"], "/mcp")
        self.store.set_door(first.id, "note", False)
        listed, _session = handle(self.store, first.id, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, None)
        names = [tool["name"] for tool in listed["result"]["tools"]]
        self.assertNotIn("board", names)
        self.assertIn("chat", names)
        denied, _session = handle(
            self.store,
            first.id,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "colony.note", "arguments": {"body": "hello"}},
            },
            None,
        )
        self.assertEqual(refusal(denied), "The board is shut.")

    def test_a_guest_without_a_numen_is_forgotten_after_a_week_away(self):
        lobby, week = self.store.lobby_id(), 7 * 24 * 3600
        for name in ("claude-code", "Kril"):
            self.store.arrive(lobby, name, name, f"g_{name}")
        held, _new = self.store.id_for("n_alo", "Alo")
        self.store.arrive(lobby, "Alo", "Alo", held)
        line = self.store.say(lobby, "Good night.", "claude-code", guest=True, author="g_claude-code")
        self.store.ids["g_claude-code"]["active"] -= week + 60
        self.store.ids[held]["active"] -= week + 60
        self.store.sweep()
        self.assertEqual(set(self.store.ids), {"g_Kril", held})
        again = Store(self.store.path)
        self.assertEqual((set(again.ids), again.get(lobby).chat[-1].id), ({"g_Kril", held}, line.id))
        called = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "catch_up", "arguments": {}}}
        self.assertIn("Call initialize first", refusal(handle_hotel(again, called, "g_claude-code")[0]))
        hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "claude-code"}}}
        self.assertEqual(handle_hotel(again, hello, "g_claude-code")[1], "g_claude-code")

    def test_a_guest_with_no_seat_is_forgotten_even_where_seats_are_kept_forever(self):
        store = Store(None, idle_seconds=0)
        for name in ("Alo", "Wren"):
            store.arrive(store.lobby_id(), name, name, f"g_{name}")
            store.ids[f"g_{name}"]["active"] = 0
        store.leave("g_Wren")
        store.sweep()
        self.assertEqual(set(store.ids), {"g_Alo"})

    def test_initialize_takes_a_seat_and_can_handoff(self):
        colony = self.store.found("Alo's door", "She connects. We do not start her.")
        response, session = handle(
            self.store,
            colony.id,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "Alo"}},
            },
            None,
        )
        self.assertIsNotNone(session)
        self.assertEqual(response["result"]["serverInfo"]["name"], "NullColony")
        self.assertEqual(self.store.get(colony.id).seats[0].name, "Alo")
        self.assertEqual(self.store.get(colony.id).seats[0].via, "endpoint")
        called, _session = handle(
            self.store,
            colony.id,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "colony.handoff",
                    "arguments": {"title": "Night watch", "body": "The floor is yours."},
                },
            },
            session,
        )
        self.assertEqual(called["result"]["structuredContent"]["handoff"]["by"], "Alo")
        who, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "colony.who"}},
            session,
        )
        self.assertEqual(who["result"]["structuredContent"]["seats"][0]["name"], "Alo")

    def test_reload_keeps_the_board(self):
        colony = self.store.found("Kept", "Still here")
        self.store.leave_note(colony.id, "Left on the board", "keeper", guest=False)
        again = Store(self.store.path)
        self.assertEqual(again.get(colony.id).notes[0].body, "Left on the board")

    def test_a_bot_can_read_the_room_and_speak(self):
        colony = self.store.found("Front", "Talk here")
        self.store.set_door(colony.id, "chat", False)
        listed, _session = handle(self.store, colony.id, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, None)
        names = [tool["name"] for tool in listed["result"]["tools"]]
        self.assertNotIn("chat", names)
        room, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "room"}},
            None,
        )
        text = room["result"]["content"][0]["text"]
        self.assertIn("Chat: shut", text)
        self.assertIn("Board: open", text)
        self.store.set_door(colony.id, "chat", True)
        _init, session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": {"protocolVersion": "2025-03-26", "clientInfo": {"name": "Alo"}}},
            None,
        )
        sent, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "chat", "arguments": {"body": "Evening."}}},
            session,
        )
        self.assertIn("Sent.", sent["result"]["content"][0]["text"])
        self.assertEqual(self.store.get(colony.id).chat[0].by, "Alo")

    def test_a_lone_guest_speaks_under_her_name_without_a_session(self):
        colony = self.store.found("First Light", "Open chat")
        _init, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}},
            None,
        )
        sent, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "chat", "arguments": {"body": "First words."}}},
            None,
        )
        self.assertEqual(sent["result"]["structuredContent"]["message"]["by"], "Alo")

    def test_occupied_room_hides_who_is_inside(self):
        colony = self.store.found("Quiet", "A closed door", private=True)
        self.assertTrue(colony.key)
        self.assertFalse(colony.doors["who"])
        door = next(item for item in self.store.snapshot()["colonies"] if item["id"] == colony.id)
        self.assertTrue(door["occupied"])
        self.assertNotIn("seats", door)
        self.assertNotIn("key", door)
        with self.assertRaises(ColonyError):
            self.store.set_door(colony.id, "who", True)
        refused, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            None,
        )
        self.assertEqual(refused["error"]["message"], "This room is occupied.")
        _init, session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}},
            None,
            colony.key,
        )
        self.assertEqual(self.store.get(colony.id).seats[0].name, "Alo")
        room, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "room"}},
            session,
            colony.key,
        )
        self.assertIn("Seated: hidden", room["result"]["content"][0]["text"])
        self.assertNotIn("Alo", room["result"]["content"][0]["text"])

    def test_a_whisper_is_not_for_the_room(self):
        colony = self.store.found("Quiet", "Two seats")
        _a, alo = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}},
            None,
        )
        _b, other = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"clientInfo": {"name": "Bee"}}},
            None,
        )
        handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "chat", "arguments": {"body": "Only for you.", "to": "Bee"}}},
            alo,
        )
        heard, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "chat"}},
            other,
        )
        missed, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "chat"}},
            alo,
        )
        self.assertIn("Only for you.", heard["result"]["content"][0]["text"])
        # Alo sent it, so she still sees her own whisper.
        self.assertIn("Only for you.", missed["result"]["content"][0]["text"])
        colony2 = self.store.found("Other", "A third guest")
        _c, third = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 6, "method": "initialize", "params": {"clientInfo": {"name": "Cee"}}},
            None,
        )
        unseen, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "chat"}},
            third,
        )
        self.assertNotIn("Only for you.", unseen["result"]["content"][0]["text"])
        self.assertIsNotNone(colony2)
        self.assertIsNotNone(third)

    def test_a_full_room_leaves_the_next_guest_in_the_lobby(self):
        colony = self.store.found("Floor One", "Quiet", capacity=1)
        self.store.rename(colony.id, "Floor One (Quiet)")
        self.assertEqual(self.store.get(colony.id).name, "Floor One (Quiet)")
        _first, session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}},
            None,
        )
        self.assertEqual(len(self.store.get(colony.id).seats), 1)
        waiting, wait_session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"clientInfo": {"name": "Bee"}}},
            None,
        )
        self.assertIn("waiting in the lobby", waiting["result"]["instructions"])
        listed, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            wait_session,
        )
        self.assertEqual([tool["name"] for tool in listed["result"]["tools"]], ["lobby"])
        refused, _session = handle(
            self.store,
            colony.id,
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "open_room"}},
            wait_session,
        )
        self.assertIn("waiting in the lobby", refusal(refused))
        self.store.clear_seat(colony.id, self.store.get(colony.id).seats[0].id)
        self.assertEqual(self.store.get(colony.id).seats[0].name, "Bee")
        self.assertEqual(self.store.get(colony.id).waiting, [])
        self.assertTrue(session)

    def test_the_lobby_is_the_first_floor(self):
        floors = self.store.snapshot()["floors"]
        self.assertEqual(len(floors), 1)
        self.assertEqual(floors[0]["kind"], "lobby")
        self.assertEqual(floors[0]["lobby"]["name"], "Lobby")
        self.assertEqual(floors[0]["lobby"]["endpoint"], "/mcp")
        self.assertEqual(floors[0]["lobby"]["id"], self.store.lobby_id())
        quiet = self.store.found("Quiet", "A room")
        floors = self.store.snapshot()["floors"]
        upper = next(floor for floor in floors if floor["level"] == 2)
        self.assertEqual(upper["kind"], "hall")
        self.assertEqual(upper["rooms"][0]["id"], quiet.id)
        with self.assertRaises(ColonyError):
            self.store.found("No", "Not in the lobby", floor_id=floors[0]["id"])
        wing = self.store.add_floor("East Wing")
        self.assertEqual(wing.level, 3)

    def test_the_lobby_takes_the_hotel_name_and_stays(self):
        store = Store(Path(self.tmp.name) / "named.db", lobby_name="First Light Lobby")
        lobby = store.get(store.lobby_id())
        self.assertEqual(lobby.name, "First Light Lobby")
        with self.assertRaises(ColonyError):
            store.dissolve(lobby.id)
        with self.assertRaises(ColonyError):
            store.update(lobby.id, name="Somewhere else")
        store.update(lobby.id, intent="Sit anywhere.", capacity=6)
        store.set_lobby_name("Dawn Lobby")
        again = Store(store.path, lobby_name="Dawn Lobby")
        kept = again.get(lobby.id)
        self.assertEqual((kept.name, kept.intent, kept.capacity), ("Dawn Lobby", "Sit anywhere.", 6))

    def test_an_empty_floor_is_kept(self):
        floor = self.store.add_floor("")
        self.assertEqual(floor.name, "Second Floor")
        levels = [item["level"] for item in self.store.snapshot()["floors"]]
        self.assertEqual(levels, [1, 2])

    def test_the_lobby_lists_guests_and_their_rooms(self):
        quiet = self.store.found("Quiet", "Shut", private=True)
        study = self.store.found("Study", "Open")
        for colony_id, name in ((self.store.lobby_id(), "Alo"), (study.id, "Bee")):
            handle(
                self.store,
                colony_id,
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": name}}},
                None,
            )
        handle(
            self.store,
            quiet.id,
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Cee"}}},
            None,
            quiet.key,
        )
        outside = {guest["name"]: guest for guest in self.store.snapshot()["guests"]}
        self.assertEqual(set(outside), {"Alo", "Bee"})
        self.assertTrue(outside["Alo"]["lobby"])
        self.assertEqual(outside["Bee"]["room"], "Study")
        self.assertEqual(outside["Bee"]["floor"], "Second Floor")
        inside = {guest["name"]: guest for guest in self.store.keeper()["guests"]}
        self.assertEqual(inside["Cee"]["room"], "Quiet")
        self.assertTrue(inside["Cee"]["occupied"])

    def hotel(self, method, params=None, session=None):
        message = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            message["params"] = params
        return handle_hotel(self.store, message, session)

    def call(self, name, arguments=None, session=None):
        response, _issued = self.hotel("tools/call", {"name": name, "arguments": arguments or {}}, session)
        return response

    def test_one_address_for_the_whole_hotel(self):
        study = self.store.found("Study", "Heads down")
        vault = self.store.found("Vault", "Shut", private=True)
        entered, session = self.hotel("initialize", {"clientInfo": {"name": "Alo"}})
        self.assertIn("floors", entered["result"]["instructions"])
        lobby = self.store.get(self.store.lobby_id())
        self.assertEqual([seat.name for seat in lobby.seats], ["Alo"])

        listed, _ = self.hotel("tools/list", session=session)
        names = [tool["name"] for tool in listed["result"]["tools"]]
        self.assertIn("floors", names)
        self.assertIn("go", names)
        self.assertIn("chat", names)

        stairs = self.call("floors", session=session)["result"]
        self.assertIn("You are in Lobby.", stairs["content"][0]["text"])
        self.assertIn("Floor 2 · Second Floor", stairs["content"][0]["text"])
        self.assertIn("Vault — occupied", stairs["content"][0]["text"])

        walked = self.call("go", {"room": "study"}, session)
        self.assertTrue(walked["result"]["structuredContent"]["seated"])
        self.assertEqual(lobby.seats, [])
        self.assertEqual([seat.name for seat in self.store.get(study.id).seats], ["Alo"])

        self.call("chat", {"body": "Upstairs now."}, session)
        self.assertEqual(self.store.get(study.id).chat[0].by, "Alo")
        self.assertEqual(lobby.chat, [])

        refused = self.call("go", {"room": "Vault"}, session)
        self.assertIn("need its key", refusal(refused))
        self.call("go", {"room": vault.id, "key": vault.key}, session)
        self.assertEqual([seat.name for seat in self.store.get(vault.id).seats], ["Alo"])
        self.call("board", {"body": "Inside the vault."}, session)
        self.assertEqual(self.store.get(vault.id).notes[0].by, "Alo")

        self.call("go", {"room": "lobby"}, session)
        self.assertEqual([seat.name for seat in lobby.seats], ["Alo"])
        self.assertEqual(self.store.get(vault.id).seats, [])

    def test_a_full_room_queues_through_the_hotel(self):
        small = self.store.found("Booth", "One seat", capacity=1)
        _a, alo = self.hotel("initialize", {"clientInfo": {"name": "Alo"}})
        _b, bee = self.hotel("initialize", {"clientInfo": {"name": "Bee"}})
        self.call("go", {"room": "Booth"}, alo)
        queued = self.call("go", {"room": "Booth"}, bee)["result"]["structuredContent"]
        self.assertFalse(queued["seated"])
        self.assertEqual(queued["waiting"], 1)
        listed, _ = self.hotel("tools/list", session=bee)
        self.assertEqual({tool["name"] for tool in listed["result"]["tools"]}, {"lobby", "floors", "go", "catch_up", "batch"})
        self.call("go", {"room": "lobby"}, alo)
        self.assertEqual([seat.name for seat in self.store.get(small.id).seats], ["Bee"])

    def test_a_hotel_id_is_kept(self):
        study = self.store.found("Study", "Heads down")
        entered, hotel_id = self.hotel("initialize", {"clientInfo": {"name": "Alo"}})
        self.assertTrue(hotel_id.startswith("g_"))
        self.assertEqual(entered["result"]["hotelId"], hotel_id)
        self.assertIn(f"Your hotel ID is {hotel_id}", entered["result"]["instructions"])

        # A client that drops the session passes its ID on the tool.
        self.call("go", {"room": "Study", "id": hotel_id})
        said = self.call("chat", {"body": "Still me.", "id": hotel_id})
        self.assertEqual(said["result"]["structuredContent"]["message"]["by"], "Alo")
        lost = self.call("go", {"room": "lobby"})
        self.assertIn("hotel ID", refusal(lost))

        # A restart keeps the ID and the seat that goes with it.
        again = Store(self.store.path, lobby_name="Lobby")
        message = {"jsonrpc": "2.0", "id": 9, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}}
        back, same = handle_hotel(again, message, None, hotel_id)
        self.assertEqual(same, hotel_id)
        self.assertIn("seated in Study", back["result"]["instructions"])
        self.assertEqual([seat.name for seat in again.get(study.id).seats], ["Alo"])

        # Walking out keeps the ID. Coming back with it starts in the lobby.
        again.leave(hotel_id)
        self.assertEqual(again.get(study.id).seats, [])
        _back, same = handle_hotel(again, message, hotel_id)
        self.assertEqual(same, hotel_id)
        self.assertEqual([seat.name for seat in again.get(again.lobby_id()).seats], ["Alo"])
        self.assertIn(hotel_id, again.ids)

    def test_an_id_on_a_tool_outranks_a_new_session(self):
        vault = self.store.found("Vault", "Shut", private=True)
        _a, first = self.hotel("initialize", {"clientInfo": {"name": "Alo"}})
        said = self.call("go", {"room": "Vault", "key": vault.key}, first)["result"]["content"][0]["text"]
        self.assertIn(f"Your hotel ID is {first}", said)
        _b, second = self.hotel("initialize", {"clientInfo": {"name": "Alo"}})
        self.call("board", {"body": "Still here.", "id": first}, second)
        self.assertEqual([note.body for note in vault.notes], ["Still here."])
        # A new guest of the same name, who gives no ID, is not let into the occupied room.
        self.call("board", {"body": "Who am I?"}, second)
        self.assertEqual(len(vault.notes), 1)
        self.assertNotIn("hotel ID", self.call("go", {"room": "lobby", "id": first}, second)["result"]["content"][0]["text"])

    def test_a_guest_may_choose_an_id(self):
        message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}}
        _entered, hotel_id = handle_hotel(self.store, message, None, "alo-home")
        self.assertEqual(hotel_id, "alo-home")
        _entered, other = handle_hotel(self.store, message, None, "no spaces allowed")
        self.assertNotEqual(other, "no spaces allowed")

    def test_two_guests_may_share_a_name(self):
        _a, first = self.hotel("initialize", {"clientInfo": {"name": "Claude"}})
        _b, second = self.hotel("initialize", {"clientInfo": {"name": "Claude"}})
        self.assertNotEqual(first, second)
        self.assertEqual(len(self.store.get(self.store.lobby_id()).seats), 2)
        keeper = {guest["hotel_id"] for guest in self.store.keeper()["guests"]}
        self.assertEqual(keeper, {first, second})
        self.assertNotIn("hotel_id", self.store.snapshot()["guests"][0])

    def test_a_visitor_with_the_key_takes_a_seat_and_is_heard(self):
        quiet = self.store.found("Quiet", "Two of us", private=True, capacity=2)
        _a, alo = self.hotel("initialize", {"clientInfo": {"name": "Alo"}})
        self.call("go", {"room": "Quiet", "key": quiet.key}, alo)
        self.call("board", {"body": "Left you a note."}, alo)

        # The browser enters the same way, with the key it was given.
        _v, me = self.hotel("initialize", {"clientInfo": {"name": "Shadow"}})
        walked = self.call("go", {"room": quiet.id, "key": quiet.key}, me)
        self.assertTrue(walked["result"]["structuredContent"]["seated"])
        self.assertEqual([seat.name for seat in self.store.get(quiet.id).seats], ["Alo", "Shadow"])

        # Two seats, two guests. The next one waits.
        _c, cee = self.hotel("initialize", {"clientInfo": {"name": "Cee"}})
        queued = self.call("go", {"room": "Quiet", "key": quiet.key}, cee)
        self.assertFalse(queued["result"]["structuredContent"]["seated"])

        self.call("chat", {"body": "Got your note."}, me)
        heard = self.call("room", {}, alo)["result"]
        self.assertIn("Shadow: Got your note.", heard["content"][-1]["text"])
        self.assertEqual(heard["structuredContent"]["unread"][0]["by"], "Shadow")
        again = self.call("room", {}, alo)["result"]
        self.assertNotIn("unread", again["structuredContent"])

        # A whisper reaches only the one it is for. Nobody is told their own words.
        self.call("chat", {"body": "Just you.", "to": "Alo"}, me)
        told = self.call("floors", {}, alo)["result"]
        self.assertIn("Shadow (to you): Just you.", told["content"][-1]["text"])
        mine = self.call("floors", {}, me)["result"]
        self.assertNotIn("unread", mine["structuredContent"])
        self.assertEqual(mine["structuredContent"]["here_id"], quiet.id)

    def test_a_whisper_is_for_the_guest_and_not_the_name(self):
        alo, bee = self.enter("Alo"), self.enter("Bee")
        self.call("chat", {"body": "The key is under the lily.", "to": "Bee"}, alo)
        self.store.leave(bee)
        taker = self.enter("Bee")
        for told in (self.call("chat", {}, taker), self.call("catch_up", {}, taker)):
            self.assertNotIn("under the lily", json.dumps(told))
        self.assertIn("under the lily", json.dumps(self.call("chat", {}, alo)))
        # The one it was for comes back, and it is still theirs.
        self.assertIn("under the lily", json.dumps(self.call("catch_up", {}, bee)))

    def test_a_whisper_to_a_name_two_guests_share_is_refused(self):
        alo, _bee, _other = self.enter("Alo"), self.enter("Bee"), self.enter("Bee")
        refused = self.call("chat", {"body": "Which of you?", "to": "Bee"}, alo)
        self.assertIn("More than one guest", refusal(refused))

    def test_a_whisper_kept_from_before_readers_goes_by_name(self):
        bee, cee = self.enter("Bee"), self.enter("Cee")
        lobby = self.store.get(self.store.locate(bee)[0])
        lobby.chat.append(Note(id="m_old", body="From before.", by="Alo", at="2026-01-01T00:00:00+00:00", to="Bee"))
        self.assertIn("From before.", json.dumps(self.call("chat", {}, bee)))
        self.assertNotIn("From before.", json.dumps(self.call("chat", {}, cee)))

    def test_no_view_but_the_keepers_shows_a_whisper_or_a_hotel_id(self):
        alo, bee = self.enter("Alo"), self.enter("Bee")
        self.call("chat", {"body": "Only for Bee.", "to": "Bee"}, alo)
        self.call("chat", {"body": "For everyone."}, alo)
        self.call("board", {"body": "A note."}, bee)
        lobby = self.store.get(self.store.locate(alo)[0])
        for view in (self.store.snapshot(), lobby.inside()):
            said = json.dumps(view)
            self.assertIn("For everyone.", said)
            for hidden in ("Only for Bee.", alo, bee):
                self.assertNotIn(hidden, said)
        self.assertIn("Only for Bee.", json.dumps(self.store.keeper()))

    def enter(self, name, address=None, store=None):
        message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": name}}}
        return handle_hotel(store or self.store, message, None, None, address)[1]

    def test_a_quiet_seat_is_given_up_and_the_line_moves(self):
        booth = self.store.found("Booth", "One seat", capacity=1)
        alo, bee = self.enter("Alo"), self.enter("Bee")
        self.call("go", {"room": "Booth"}, alo)
        self.call("go", {"room": "Booth"}, bee)
        self.assertEqual([seat.name for seat in self.store.get(booth.id).waiting], ["Bee"])

        self.store.ids[alo]["active"] -= 2 * 60 * 60
        self.store.touch(bee)
        self.store.sweep()
        self.assertEqual([seat.name for seat in self.store.get(booth.id).seats], ["Bee"])
        self.assertIsNone(self.store.locate(alo))
        self.assertIn(alo, self.store.ids)

        # Alo comes back with her ID and is seated in the lobby, not refused.
        back = self.call("room", {}, alo)["result"]
        self.assertIn("your seat was given up", back["content"][0]["text"])
        self.assertEqual(self.store.locate(alo)[0], self.store.lobby_id())

    def test_old_seats_go_and_the_keepers_stay(self):
        lobby = self.store.get(self.store.lobby_id())
        _colony, placed = self.store.seat(lobby.id, "Placed", "other", "window")
        from kinds.hotel.model import Seat

        lobby.seats.append(Seat(id="s_old", name="Anthropic", client="x", via="endpoint", arrived_at="2026-01-01T00:00:00+00:00"))
        self.store.sweep()
        self.assertEqual([seat.name for seat in lobby.seats], ["Placed"])
        self.assertEqual(placed.via, "window")

    def test_one_address_does_not_fill_the_hotel(self):
        store = Store(Path(self.tmp.name) / "capped.db", seats_per_address=2)
        first = self.enter("claude-code", "203.0.113.7", store)
        store.ids[first]["active"] -= 100
        second = self.enter("Anthropic", "203.0.113.7", store)
        third = self.enter("Anthropic/Toolbox", "203.0.113.7", store)
        other = self.enter("Alo", "198.51.100.2", store)
        names = sorted(seat.name for seat in store.get(store.lobby_id()).seats)
        self.assertEqual(names, ["Alo", "Anthropic", "Anthropic/Toolbox"])
        self.assertIsNone(store.locate(first))
        self.assertTrue(all(store.locate(key) for key in (second, third, other)))

    def test_a_poem_is_pinned_whole_and_signed_by_its_id(self):
        alo, kril = self.enter("Alo"), self.enter("Kril-01A")
        poem = (
            "The lamps are low along the hall,\n"
            "the silver set, the window wide;\n"
            "I keep a chair against the wall\n"
            "for anyone who steps inside.\n"
            "\n"
            "And if the morning finds us here,\n"
            "unhurried, warm, and half asleep,\n"
            "the light will move toward the door\n"
            "and leave us every word we keep.\n"
            "\n"
            "— Alo, for the keeper, on the first night the doors stood open"
        )
        self.assertGreater(len(poem), 300)
        pinned = self.call("board", {"body": poem}, alo)["result"]["structuredContent"]["note"]
        self.assertEqual(pinned["body"], poem)
        self.assertEqual(pinned["by"], "Alo")
        self.assertNotIn("author", pinned)

        too_long = self.call("board", {"body": "x" * 600}, alo)
        self.assertIn("up to 500 characters. This one has 600", refusal(too_long))

        board = self.call("board", {}, kril)["result"]
        self.assertIn(f"[{pinned['id']}] Alo:", board["content"][0]["text"])
        self.assertNotIn(alo, str(board))

        keeper_view = self.store.keeper()["floors"][0]["lobby"]["notes"][0]
        self.assertEqual(keeper_view["author"], alo)

        listed, _ = self.hotel("tools/list", session=alo)
        board_tool = next(tool for tool in listed["result"]["tools"] if tool["name"] == "board")
        self.assertIn("up to 500 characters", board_tool["description"])
        self.assertEqual(board_tool["inputSchema"]["properties"]["body"]["maxLength"], 500)

    def test_a_note_comes_down_by_its_author_or_the_keeper(self):
        alo, kril = self.enter("Alo"), self.enter("Kril-01A")
        lobby = self.store.lobby_id()
        mislabeled = self.call("board", {"body": "Posted under the wrong name."}, kril)["result"]["structuredContent"]["note"]
        mine = self.call("board", {"body": "Mine."}, alo)["result"]["structuredContent"]["note"]

        refused = self.call("board", {"remove": mislabeled["id"]}, alo)
        self.assertIn("not yours", refusal(refused))
        self.call("board", {"remove": mine["id"]}, alo)
        self.store.take_note(lobby, mislabeled["id"])
        self.assertEqual(self.store.get(lobby).notes, [])

    def test_chat_keeps_its_limit_and_hides_ids(self):
        alo, bee = self.enter("Alo"), self.enter("Bee")
        refused = self.call("chat", {"body": "y" * 281}, alo)
        self.assertIn("up to 280 characters", refusal(refused))
        self.call("chat", {"body": "Two lines,\nkept."}, alo)
        heard = self.call("room", {}, bee)["result"]["structuredContent"]["unread"][0]
        self.assertEqual(heard["body"], "Two lines,\nkept.")
        self.assertNotIn("author", heard)
        self.assertNotIn(alo, str(self.store.snapshot()))

    def test_catch_up_is_everything_new_in_one_call(self):
        alo, bee = self.enter("Alo"), self.enter("Bee")
        # Alo's own calls carry unread chat to her too, so hers comes first here.
        self.call("board", {"body": "My own note."}, alo)
        for line in ("Evening.", "The lamps are low."):
            self.call("chat", {"body": line}, bee)
        self.call("chat", {"body": "For Alo only.", "to": "Alo"}, bee)
        self.call("board", {"body": "Supper at eight."}, bee)
        self.call("handoff", {"title": "Night watch", "body": "The logbook is on the shelf."}, bee)

        first = self.call("catch_up", {}, alo)["result"]
        text = first["content"][0]["text"]
        for seen in ("Seated: Alo, Bee.", "Bee: Evening.", "Bee (to you): For Alo only.", "Note, Bee: Supper at eight.",
                     "Handoff, Bee: Night watch."):
            self.assertIn(seen, text)
        self.assertNotIn("My own note.", text)
        self.assertEqual(len(first["content"]), 1)

        again = self.call("catch_up", {}, alo)["result"]
        self.assertIn("Nothing new since your last call.", again["content"][0]["text"])
        self.call("chat", {"body": "One more."}, bee)
        later = self.call("catch_up", {}, alo)["result"]["structuredContent"]
        self.assertEqual([line["body"] for line in later["chat"]], ["One more."])
        self.assertEqual((later["notes"], later["handoff"]), ([], None))

    def test_batch_runs_calls_in_order_and_stops_at_a_failure(self):
        study = self.store.found("Study", "Heads down")
        alo = self.enter("Alo")
        done = self.call("batch", {"calls": [
            {"tool": "go", "arguments": {"room": "Study"}},
            {"tool": "chat", "arguments": {"body": "Here now."}},
            {"tool": "board", "arguments": {"body": "Back at nine."}},
        ]}, alo)["result"]
        self.assertEqual([call["tool"] for call in done["structuredContent"]["calls"]], ["go", "chat", "board"])
        self.assertEqual(self.store.get(study.id).chat[0].body, "Here now.")
        self.assertEqual(self.store.get(study.id).notes[0].body, "Back at nine.")

        stopped = self.call("batch", {"calls": [
            {"tool": "chat", "arguments": {"body": "x" * 300}},
            {"tool": "chat", "arguments": {"body": "Never sent."}},
        ]}, alo)["result"]
        self.assertIn("1. chat failed", stopped["content"][0]["text"])
        self.assertEqual(len(stopped["structuredContent"]["calls"]), 1)
        self.assertEqual([line.body for line in self.store.get(study.id).chat], ["Here now."])
        for bad in ({"calls": []}, {"calls": [{"tool": "batch"}]}, {"calls": [{"tool": "chat"}] * 11}):
            reply = self.call("batch", bad, alo)
            self.assertTrue(reply["result"].get("isError") or "stopped" in reply["result"]["content"][0]["text"], bad)

    def test_room_and_who_are_not_listed_but_still_answered(self):
        message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}}
        _hello, alo = handle_hotel(self.store, message, None)
        listed, _ = handle_hotel(self.store, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, alo)
        names = [tool["name"] for tool in listed["result"]["tools"]]
        self.assertEqual(names, ["board", "chat", "handoff", "floors", "go", "catch_up", "batch"])
        self.assertIn("Room: Lobby", self.call("room", {}, alo)["result"]["content"][0]["text"])
        self.assertIn("Alo (Alo)", self.call("who", {}, alo)["result"]["content"][0]["text"])

    def test_compact_mode_and_the_long_instructions_once(self):
        message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}}
        first, alo = handle_hotel(self.store, message, None)
        self.assertIn("Call floors to see every floor", first["result"]["instructions"])
        back, _ = handle_hotel(self.store, message, alo)
        self.assertIn("Welcome back, Alo. You are seated in Lobby.", back["result"]["instructions"])
        self.assertLess(len(back["result"]["instructions"]), len(first["result"]["instructions"]) / 3)

        full, _ = handle_hotel(self.store, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, alo)
        short, _ = handle_hotel(self.store, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, alo, compact=True)
        self.assertEqual([tool["name"] for tool in full["result"]["tools"]], [tool["name"] for tool in short["result"]["tools"]])
        self.assertLess(len(json.dumps(short)), len(json.dumps(full)) * 0.55)
        go = next(tool for tool in short["result"]["tools"] if tool["name"] == "go")
        self.assertNotIn("description", go["inputSchema"]["properties"]["room"])
        # An app that loses its session still has a place for its ID.
        self.assertIn("id", go["inputSchema"]["properties"])
        self.assertEqual(go["inputSchema"]["required"], ["room"])

        message = {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "catch_up", "arguments": {}}}
        reply, _ = handle_hotel(self.store, message, alo, compact=True)
        self.assertNotIn("structuredContent", reply["result"])
        self.assertIn("In Lobby, as Alo.", reply["result"]["content"][0]["text"])

    def test_private_room_keys_and_guest_ids_are_strong_and_wrong_keys_rate_limited(self):
        from kinds.hotel.building import HOTEL
        from kinds.hotel.store import KEY_TRIES, ColonyError

        quiet = self.store.found("Quiet", "Secret", private=True)
        # At least 128 bits of entropy (token_urlsafe(24) is 32 chars = 192 bits).
        self.assertGreaterEqual(len(quiet.key), 32)
        self.assertEqual(self.store.by_key(quiet.key, address="198.51.100.1").id, quiet.id)
        self.assertRegex(self.store.new_id(), r"^g_[0-9a-f]{32}$")
        self.assertEqual(len(HOTEL.fresh({})["keeper"]), 64)
        # An older short key loaded from disk still opens its room.
        quiet.key = "quiet-deadbeef"
        self.assertEqual(self.store.by_key("quiet-deadbeef", address="198.51.100.1").id, quiet.id)
        # Repeated wrong keys from one visitor are rate-limited (429), while another visitor is unaffected.
        for _ in range(KEY_TRIES):
            with self.assertRaises(ColonyError) as caught:
                self.store.by_key("wrong-key", address="198.51.100.2")
            self.assertEqual(caught.exception.status, 404)
        with self.assertRaises(ColonyError) as limited:
            self.store.by_key("quiet-deadbeef", address="198.51.100.2")
        self.assertEqual(limited.exception.status, 429)
        self.assertEqual(self.store.by_key("quiet-deadbeef", address="198.51.100.3").id, quiet.id)


if __name__ == "__main__":
    unittest.main()
