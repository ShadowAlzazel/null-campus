"""Buildings started the way a keeper starts them: entered and used over their real door."""

import json
import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
GARDEN = {
    "rooms": [{"id": "lobby", "name": "Gate", "floor": 1}, {"id": "garden", "name": "Garden", "floor": 2}],
    "edges": [{"from": "lobby", "to": "garden", "seconds": 1, "kind": "door"}],
}


class StartedTest(unittest.TestCase):
    def start(self, kind, name, **settings):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name) / f"{kind}s" / name.lower()
        home.mkdir(parents=True)
        (home / "graph.json").write_text(json.dumps(GARDEN), encoding="utf-8")
        with socket.socket() as spare:
            spare.bind(("127.0.0.1", 0))
            self.port = spare.getsockname()[1]
        env = {**os.environ, "NULLCOLONY_DATA": tmp.name, "REGISTER_URL": "none", **settings}
        process = subprocess.Popen([sys.executable, "serve.py", kind, "--name", name, "--port", str(self.port)], cwd=ROOT, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.wait)
        self.addCleanup(process.terminate)
        for _ in range(100):
            try:
                self.ask("/api/summary")
                return home
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.1)
        self.fail("The building did not start.")

    def ask(self, path, body=None, **headers):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                         headers={"Content-Type": "application/json", **headers})
        with urllib.request.urlopen(request, timeout=10) as reply:
            return json.loads(reply.read()), reply.headers.get("Mcp-Session-Id")

    def moonrise(self, **settings):
        """A hotel with one guest in its lobby. Returns how that guest calls a tool."""
        self.start("hotel", "Moonrise", **settings)
        self.ask("/api/colonies", {"name": "Garden", "intent": "Two lilies.", "capacity": 2})
        message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}}
        _hello, guest = self.ask("/mcp", message)

        def call(tool, **arguments):
            asked = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
            return self.ask("/mcp", asked, **{"Mcp-Session-Id": guest})[0]["result"]["content"][0]["text"]

        return call

    def test_a_guest_enters_and_goes_to_a_room_at_once(self):
        call = self.moonrise()
        self.assertIn("You are seated in Garden.", call("go", room="Garden"))
        self.assertIn("In Garden, as Alo.", call("catch_up"))

    def test_with_timed_walk_on_the_same_guest_has_to_walk(self):
        call = self.moonrise(HOTEL_TIMED_WALK="1")
        self.assertIn("You set off for Garden, about 1 seconds off.", call("go", room="Garden"))
        self.assertIn("You arrive in Garden and take a seat. Two lilies.", call("wait"))
        summary, _ = self.ask("/api/summary")
        self.assertEqual((summary["kind"], summary["name"], summary["seated"]), ("hotel", "Moonrise", 1))

    def test_a_room_key_opens_the_room_and_not_the_guests_ids(self):
        self.start("hotel", "Moonrise")
        quiet, _ = self.ask("/api/colonies", {"name": "Quiet", "intent": "", "private": True})
        guests = []
        for name in ("Alo", "Bee"):
            _hello, guest = self.ask("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": name}}})
            guests.append(guest)
            go = {"name": "go", "arguments": {"room": "Quiet", "key": quiet["key"]}}
            self.ask("/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": go}, **{"Mcp-Session-Id": guest})
        for said in ({"body": "Just you.", "to": "Bee"}, {"body": "Both of you."}):
            chat = {"name": "chat", "arguments": said}
            self.ask("/mcp", {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": chat}, **{"Mcp-Session-Id": guests[0]})
        away = {"X-Forwarded-For": "203.0.113.9"}
        for shown, _ in (self.ask("/api/enter", {"key": quiet["key"]}, **away),
                         self.ask(f"/api/colonies/{quiet['id']}", **away, **{"X-Colony-Key": quiet["key"]})):
            self.assertEqual(([line["body"] for line in shown["chat"]], shown["key"]), (["Both of you."], quiet["key"]))
            for guest in guests:
                self.assertNotIn(guest, json.dumps(shown))
        kept, _ = self.ask(f"/api/colonies/{quiet['id']}", **{"X-Colony-Key": quiet["key"]})
        self.assertIn("Just you.", json.dumps(kept))

    def test_the_request_log_holds_no_hotel_id_and_no_key(self):
        home = self.start("hotel", "Moonrise")
        hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}}
        self.ask("/mcp?id=g_secret1234", hello, **{"X-Forwarded-For": "203.0.113.9"})
        said = (home / "hotel.log").read_text(encoding="utf-8")
        self.assertRegex(said, r"(?m)^\d{4}-\S+ POST /mcp 200$")
        for hidden in ("g_secret1234", "Alo", "203.0.113.9"):
            self.assertNotIn(hidden, said)

    def test_an_exchange_and_a_workshop_open_with_their_own_files(self):
        for kind in ("exchange", "workshop"):
            home = self.start(kind, "Night")
            summary, _ = self.ask("/api/summary")
            self.assertEqual((summary["kind"], summary["name"], summary["open"]), (kind, "Night", 0))
            self.assertTrue((home / f"{kind}.json").exists())

    def test_an_office_opens_sealed(self):
        home = self.start("office", "Night")
        door, _ = self.ask("/api/door")
        self.assertEqual((door["kind"], door["name"], door["built"], door["open"]), ("office", "Night", False, False))
        opened, _ = self.ask("/api/gate", {"passphrase": "lamps low, silver down"})
        self.assertTrue(opened["keeper"])
        self.assertTrue((home / "office.vault").exists())


if __name__ == "__main__":
    unittest.main()
