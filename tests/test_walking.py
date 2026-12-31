"""Walking: go at once, or with a timed walk in real time with wait; and how every reply ends."""

import random
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from engine import layout, reply
from engine.graph import Graph
from kinds.hotel.network import handle_hotel
from kinds.hotel.store import Store
from tests.test_doors import refusal


class Clock:
    """Time that moves only when someone waits. Whatever is in during happens on the first wait."""

    def __init__(self):
        self.now = 1_000_000.0
        self.during = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        while self.during:
            self.during.pop(0)()


class WalkingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.clock = Clock()
        self.store = self.first_light()
        self.study = self.store.found("Study", "A bright window and two lilies.", capacity=4)
        self.quiet = self.store.found("Quiet 2-1", "Two of us", private=True, capacity=2)
        self.store.found("Quiet 2-2", "Two of us", private=True, capacity=2)

    def tearDown(self):
        self.tmp.cleanup()

    def first_light(self):
        return Store(Path(self.tmp.name) / "hotel_state.db", lobby_name="First Light Lobby",
                     timed=True, clock=self.clock, sleep=self.clock.sleep)

    def enter(self, name, store=None):
        message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": name}}}
        return handle_hotel(store or self.store, message, None)[1]

    def call(self, name, arguments=None, session=None, store=None):
        message = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments or {}}}
        return handle_hotel(store or self.store, message, session)[0]

    def text(self, response):
        return "\n".join(part["text"] for part in response["result"]["content"])

    def test_the_lobby_to_the_study_takes_a_flight_and_a_hall(self):
        alo = self.enter("Alo")
        walked = self.call("go", {"room": "Study"}, alo)
        self.assertIn("You set off for Study, about 18 seconds off. You are on the stairs now.", self.text(walked))
        self.assertEqual(walked["result"]["structuredContent"]["walking"]["seconds"], 18)
        self.assertEqual(self.store.get(self.store.lobby_id()).seats, [])
        self.assertEqual(self.store.get(self.study.id).seats, [])

        refused = self.call("say", {"body": "Hello?"}, alo)
        self.assertIn("on your way to Study", refusal(refused))

        started = self.clock.now
        arrived = self.call("wait", {}, alo)
        self.assertIn("You arrive in Study and take a seat. A bright window and two lilies.", self.text(arrived))
        self.assertAlmostEqual(self.clock.now - started, 18, delta=1)
        self.assertEqual([seat.name for seat in self.store.get(self.study.id).seats], ["Alo"])

    def test_go_takes_the_shortest_walk_and_keyed_rooms_still_need_their_key(self):
        alo = self.enter("Alo")
        refused = self.call("go", {"room": "Quiet 2-1"}, alo)
        self.assertIn("You need its key", refusal(refused))
        walked = self.call("go", {"room": "Quiet 2-1", "key": self.quiet.key}, alo)
        self.assertEqual(walked["result"]["structuredContent"]["walking"]["seconds"], 18)
        self.assertEqual([leg[1] for leg in self.store.walks[alo]["legs"]], ["stairs-2", self.quiet.id])

    def test_the_stairs_are_where_you_are_halfway(self):
        alo = self.enter("Alo")
        self.call("go", {"room": "Study"}, alo)
        self.clock.now += 8
        floors = self.text(self.call("look", {"at": "rooms"}, alo))
        self.assertIn("You are on the stairs, on your way to Study, 10 seconds off.", floors)
        self.assertIn("[on the stairs, on the way to Study ·", floors)

    def test_turning_back_finishes_the_edge_first(self):
        alo = self.enter("Alo")
        self.call("go", {"room": "Study"}, alo)
        self.clock.now += 5
        turned = self.call("go", {"room": "lobby"}, alo)
        self.assertEqual(turned["result"]["structuredContent"]["walking"]["seconds"], 7 + 12)
        self.call("wait", {}, alo)
        self.assertEqual([seat.name for seat in self.store.get(self.store.lobby_id()).seats], ["Alo"])

    def test_wait_returns_when_someone_speaks(self):
        alo, bee = self.enter("Alo"), self.enter("Bee")
        self.clock.during.append(lambda: self.call("say", {"body": "Evening."}, bee))
        started = self.clock.now
        heard = self.call("wait", {"seconds": 30}, alo)
        self.assertIn("Someone spoke.", self.text(heard))
        self.assertIn("Bee: Evening.", self.text(heard))
        self.assertIn("Answer Bee.", heard["result"]["structuredContent"]["suggestions"])
        self.assertLess(self.clock.now - started, 2)

        quiet = self.call("wait", {"seconds": 5}, alo)
        self.assertIn("You waited. Nothing happened.", self.text(quiet))

    def test_a_full_room_at_the_end_of_the_walk_puts_you_in_line(self):
        booth = self.store.found("Booth", "One seat", capacity=1)
        alo, bee = self.enter("Alo"), self.enter("Bee")
        self.call("go", {"room": "Booth"}, bee)
        self.call("wait", {}, bee)
        self.call("go", {"room": "Booth"}, alo)
        lined = self.text(self.call("wait", {}, alo))
        self.assertIn("You arrive at Booth, but it is full. You wait for a seat, place 1.", lined)

        self.clock.during.append(lambda: self.call("go", {"room": "lobby"}, bee))
        seated = self.text(self.call("wait", {}, alo))
        self.assertIn("A seat came free. You sit down in Booth.", seated)
        self.assertEqual([seat.name for seat in self.store.get(booth.id).seats], ["Alo"])

    def test_a_room_on_the_third_floor_is_two_flights_up(self):
        third = self.store.add_floor("Third Floor")
        self.store.found("Moon Room", "High up", floor_id=third.id)
        alo = self.enter("Alo")
        walked = self.call("go", {"room": "Moon Room"}, alo)
        self.assertEqual(walked["result"]["structuredContent"]["walking"]["seconds"], 12 + 12 + 6)

    def test_a_walk_survives_a_restart(self):
        alo = self.enter("Alo")
        self.call("go", {"room": "Study"}, alo)
        again = self.first_light()
        self.assertEqual(again.walking(alo)["to"], "Study")
        back = handle_hotel(again, {"jsonrpc": "2.0", "id": 1, "method": "initialize"}, alo)[0]
        self.assertIn("on your way to Study", back["result"]["instructions"])
        self.clock.now += 19
        again.sweep()
        self.assertEqual([seat.name for seat in again.get(self.study.id).seats], ["Alo"])

    def test_only_a_timed_hotel_offers_wait(self):
        listed = handle_hotel(self.store, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, self.enter("Alo"))[0]
        tools = {tool["name"]: tool["description"] for tool in listed["result"]["tools"]}
        self.assertIn("wait", tools)
        self.assertIn("takes time", tools["go"])

    def test_every_reply_ends_with_suggestions_then_the_status_line(self):
        alo = self.enter("Alo")
        for tool, arguments in (("floors", {}), ("catch_up", {}), ("board", {"body": "Hello, hearth."})):
            said = self.call(tool, arguments, alo)["result"]
            lines = said["content"][-1]["text"].splitlines()
            self.assertRegex(lines[-1], r"^\[First Light Lobby · floor 1 · \w+, [a-z ]+ · dawn in \d+ (minutes|hours)\]$")
            self.assertIn("You could:", lines)
            self.assertIn("Walk to Study, about 18 seconds off.", said["structuredContent"]["suggestions"])
            self.assertTrue(2 <= len(said["structuredContent"]["suggestions"]) <= 3)

        done = self.call("batch", {"calls": [{"tool": "floors"}, {"tool": "catch_up"}]}, alo)
        self.assertEqual(self.text(done).count("You could:"), 1)

    def test_floors_say_how_far_off_each_room_is(self):
        alo = self.enter("Alo")
        floors = self.text(self.call("look", {"at": "rooms"}, alo))
        self.assertIn("Study, 18 seconds off", floors)

    def test_the_status_line_reads_the_hotels_clock(self):
        moment = time.mktime((2026, 12, 25, 5, 19, 0, 0, 0, -1))
        self.assertEqual(reply.until_dawn(moment), "dawn in 41 minutes")
        self.assertEqual(reply.hour_word(5), "dawn")
        self.assertEqual(reply.weather(moment), reply.weather(moment + 60))
        self.assertIn(reply.weather(moment), reply.WEATHER)


class AtOnceTest(unittest.TestCase):
    """Without a timed walk: go arrives, nothing speaks of seconds, and wait is not offered."""

    setUp, tearDown = WalkingTest.setUp, WalkingTest.tearDown
    enter, call, text = WalkingTest.enter, WalkingTest.call, WalkingTest.text

    def first_light(self):
        return Store(Path(self.tmp.name) / "hotel_state.db", lobby_name="First Light Lobby", clock=self.clock, sleep=self.clock.sleep)

    def test_go_then_chat_in_one_batch(self):
        alo = self.enter("Alo")
        done = self.call("batch", {"calls": [{"tool": "go", "arguments": {"room": "Study"}},
                                             {"tool": "say", "arguments": {"body": "Morning."}}]}, alo)
        self.assertNotIn("stopped", self.text(done).lower())
        self.assertEqual([line.body for line in self.store.get(self.study.id).chat], ["Morning."])
        self.assertEqual(self.clock.now, 1_000_000.0)

    def test_nothing_a_guest_reads_mentions_time_or_wait(self):
        hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}}
        first, alo = handle_hotel(self.store, hello, None)
        again = handle_hotel(self.store, hello, alo)[0]
        listed = handle_hotel(self.store, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, alo)[0]
        short = handle_hotel(self.store, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, alo, compact=True)[0]
        read = [first["result"]["instructions"], again["result"]["instructions"], str(listed), str(short)]
        read += [self.text(self.call(tool, {}, alo)) for tool in ("floors", "catch_up", "room")]
        read.append(self.text(self.call("go", {"room": "Study"}, alo)))
        for said in read:
            self.assertNotRegex(said, r"\bwait to\b|call wait|'wait'|seconds|takes time")

    def test_wait_from_an_old_tool_list_is_answered_plainly(self):
        refused = self.call("wait", {}, self.enter("Alo"))
        self.assertIn("go takes you to a room at once", refusal(refused))

    def test_someone_on_the_stairs_when_the_setting_is_turned_off_arrives(self):
        timed = WalkingTest.first_light(self)
        alo = self.enter("Alo", timed)
        self.call("go", {"room": "Study"}, alo, timed)
        off = self.first_light()
        self.call("look", {"at": "rooms"}, alo, off)
        self.assertEqual([seat.name for seat in off.get(self.study.id).seats], ["Alo"])


class LayoutTest(unittest.TestCase):
    """No map is drawn: the plan comes from each room's floor and what it is near."""

    def made_up(self, seed):
        dice = random.Random(seed)
        rooms = [{"id": "0", "name": "Lobby", "floor": 1, "near": None}]
        for number in range(1, dice.randint(2, 50)):
            # Near any room at all, older or newer, so some lead round in a circle.
            rooms.append({"id": str(number), "name": f"Room {number}", "floor": dice.randint(2, 5), "near": str(dice.randint(0, 50))})
        return rooms

    def test_no_two_rooms_overlap_and_a_new_one_moves_no_other(self):
        for seed in range(200):
            rooms = self.made_up(seed)
            plan = layout.plan(rooms)
            where = {node["id"]: (node["floor"], node["x"], node["y"]) for node in plan["rooms"]}
            self.assertEqual(len(set(where.values())), len(where), seed)
            self.assertEqual(set(Graph(plan).distances("0")), set(where), "every room can be walked to")
            more = layout.plan([*rooms, {"id": "new", "name": "New", "floor": 3, "near": str(seed % 9)}])
            after = {node["id"]: (node["floor"], node["x"], node["y"]) for node in more["rooms"]}
            self.assertEqual({key: after[key] for key in where}, where, seed)

    def test_a_walk_goes_on_from_the_entrance_when_the_room_it_passed_is_gone(self):
        rooms = [{"id": "0", "name": "Lobby", "floor": 1}, {"id": "a", "name": "A", "floor": 2}, {"id": "b", "name": "B", "floor": 2, "near": "a"}]
        walk = Graph(layout.plan(rooms))
        self.assertEqual([leg[1] for leg in walk.route("0", "b")], ["stairs-2", "a", "b"])
        self.assertEqual(walk.route("gone", "b"), walk.route("0", "b"))


if __name__ == "__main__":
    unittest.main()
