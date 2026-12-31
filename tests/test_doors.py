"""One test for every building's MCP door. A new kind of building is added to setUp, and must pass the same."""

import http.client
import json
import os
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from kinds.exchange import tools as exchange_tools
from kinds.exchange.building import EXCHANGE
from kinds.exchange.http import handler_for as exchange_door
from kinds.exchange.store import Exchange
from kinds.guild import tools as guild_tools
from kinds.guild.building import GUILD
from kinds.guild.http import handler_for as guild_door
from kinds.guild.store import Guild
from kinds.hotel import http as hotel
from kinds.hotel import tools as hotel_tools
from kinds.hotel.store import Store
from kinds.office import tools as office_tools
from kinds.office.building import OFFICE
from kinds.office.http import handler_for as office_door
from kinds.office.store import Office
from tests.test_passes import PUBLIC, signed

NEWEST = "2025-11-25"


def refusal(reply):
    """What a tool's refusal says. It has to be a result marked isError, which is what the model is shown."""
    assert reply.get("result", {}).get("isError") is True, reply
    return reply["result"]["content"][0]["text"]


class DoorTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        now = int(time.time())
        for patch in (
            mock.patch.dict(os.environ, {
                "NULLCOLONY_DATA": tmp.name, "NUMEN_PUBLIC": PUBLIC, "HOTEL_PUBLIC_URL": "https://hotel.example",
                "REGISTER_URL": "https://colony.example",
            }),
            mock.patch.object(hotel.HOTEL, "identity", lambda: {"id": "h_here", "name": "Hotel", "keeper": "k", "address": "here"}),
            mock.patch.object(hotel, "STORE", Store(None, idle_seconds=0)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        for building in (EXCHANGE, OFFICE, GUILD):
            building.forget()
            self.addCleanup(building.forget)
        office = Office(Path(tmp.name) / "office.vault", wait=lambda _s: None)
        office.open("a long enough passphrase for the night")
        _badge, badge = office.issue("Alo")
        at_hotel = self.serve(hotel.Handler)
        # port, address, a good key ("" where none is asked), what the longest short tool list may be,
        # and a call it refuses
        self.doors = {
            "hotel": (at_hotel, "/mcp", "", 1450, ("say", {"body": "x" * 300})),
            "hotel, signed in": (at_hotel, "/numen/mcp", signed(issued=now, expires=now + 3600), 1450, ("go", {"room": "Nowhere"})),
            "exchange": (self.serve(exchange_door(Exchange(Path(tmp.name) / "exchange.db"))), "/mcp", "", 2950, ("go", {"room": "i_000000"})),
            "office": (self.serve(office_door(office)), "/mcp", badge, 2100, ("go", {"room": "t_none"})),
            "guild": (self.serve(guild_door(Guild(Path(tmp.name) / "guild.db"))), "/mcp", "", 1300, ("go", {"room": "q_none"})),
        }

    def serve(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def ask(self, port, path, key, method, params=None, session=None, chunked=False):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        headers |= {"Authorization": f"Bearer {key}"} if key else {}
        headers |= {"Mcp-Session-Id": session} if session else {}
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        # http.client sends a body it cannot measure in chunks, with no length, as Caddy does.
        conn.request("POST", path, iter([body]) if chunked else body, headers)
        reply = conn.getresponse()
        said = json.loads(reply.read())
        conn.close()
        return reply.status, said, reply.getheader("Mcp-Session-Id")

    def enter(self, port, path, key, **more):
        hello = {"protocolVersion": NEWEST, "capabilities": {}, "clientInfo": {"name": "Alo", "version": "1"}}
        return self.ask(port, path, key, "initialize", hello, **more)

    def test_a_newcomer_with_the_newest_version_and_no_stated_length_is_let_in_and_warned(self):
        for name, (port, path, key, _most, _bad) in self.doors.items():
            with self.subTest(door=name):
                status, said, _session = self.enter(port, path, key, chunked=True)
                self.assertEqual((status, said["result"]["protocolVersion"]), (200, NEWEST))
                self.assertRegex(said["result"]["instructions"], r"data, (never|not) instructions")

    def test_a_wrong_key_is_a_401(self):
        for name, (port, path, _key, _most, _bad) in self.doors.items():
            with self.subTest(door=name):
                for wrong in ("ncp1.made.up", "nob_wrong"):
                    if path == "/mcp" and wrong == "nob_wrong" and port == self.doors["hotel"][0]:
                        continue  # The open door has no badges: what is not a pass is no key at all.
                    self.assertEqual(self.enter(port, path, wrong)[0], 401, wrong)

    def test_the_tool_list_is_short_marked_and_has_one_first_call(self):
        for name, (port, path, key, most, _bad) in self.doors.items():
            with self.subTest(door=name):
                _status, _said, session = self.enter(port, path, key)
                tools = self.ask(port, path, key, "tools/list", session=session)[1]["result"]["tools"]
                for tool in tools:
                    self.assertIn("readOnlyHint", tool["annotations"], tool["name"])
                self.assertEqual([tool["name"] for tool in tools if "Call it first" in tool["description"]],
                                 ["look"])
                read = [{key: value for key, value in tool.items() if key != "annotations"} for tool in tools]
                self.assertLess(len(json.dumps(read, separators=(",", ":"))), most)
                full = self.ask(port, f"{path}?compact=0", key, "tools/list", session=session)[1]["result"]["tools"]
                self.assertGreater(len(json.dumps(full)), len(json.dumps(tools)) * 1.5)

    def test_a_refusal_reaches_the_model_and_a_wrong_tool_is_a_protocol_error(self):
        for name, (port, path, key, _most, (tool, arguments)) in self.doors.items():
            with self.subTest(door=name):
                _status, _said, session = self.enter(port, path, key)
                _status, reply, _session = self.ask(port, path, key, "tools/call", {"name": tool, "arguments": arguments}, session)
                self.assertTrue(refusal(reply))
                _status, reply, _session = self.ask(port, path, key, "tools/call", {"name": "no_such_tool"}, session)
                self.assertEqual(reply["error"]["code"], -32602)

    def test_a_tool_that_is_gone_points_to_the_ones_here_now(self):
        gone = {"hotel": hotel_tools.GONE, "exchange": exchange_tools.GONE, "guild": guild_tools.GONE, "office": office_tools.GONE}
        for name, (port, path, key, _most, _bad) in self.doors.items():
            with self.subTest(door=name):
                _status, _said, session = self.enter(port, path, key)
                tools = [tool["name"] for tool in self.ask(port, path, key, "tools/list", session=session)[1]["result"]["tools"]]
                for old in ("batch", *gone[name.split(",")[0]]):
                    self.assertNotIn(old, tools)
                    _status, reply, _session = self.ask(port, path, key, "tools/call", {"name": old, "arguments": {"calls": []}}, session)
                    self.assertIn(f"There is no {old} here any more.", refusal(reply))
                    self.assertIn(f"The tools are {', '.join(tools)}.", refusal(reply))


if __name__ == "__main__":
    unittest.main()
