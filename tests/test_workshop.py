"""A workshop is an exchange with a profile, kept from this machine or with the keeper's own key."""

import http.client
import json
import os
import subprocess
import sys
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from building import keychain
from kinds.exchange.building import Exchange, Workshop
from kinds.exchange.http import handler_for
from kinds.exchange.network import handle
from kinds.exchange.store import Exchange as Board

ROOT = Path(__file__).resolve().parents[1]
FANG_AND_FOX = {
    "WORKSHOP_NAME": "Fang and Fox",
    "WORKSHOP_OWNERS": "Alo, Kumi",
    "WORKSHOP_ABOUT": "Alo and Kumi's workshop.\n  They build in the open.",
    "WORKSHOP_LINKS": "GitHub=https://github.com/example/fang-and-fox, Notes=https://example.org/notes",
}


class ClassesTest(unittest.TestCase):
    def test_a_workshop_is_an_exchange_with_a_profile(self):
        self.assertEqual(Exchange.follows(), ["exchange"])
        self.assertEqual(Workshop.follows(), ["exchange", "profile"])
        self.assertEqual((Workshop.kind, Workshop().prefix, Workshop.default_port), ("workshop", "WORKSHOP", 9015))

    def test_a_workshop_keeps_its_own_files_beside_an_exchange(self):
        with TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"NULLCOLONY_DATA": tmp, **FANG_AND_FOX}, clear=True):
            workshop, exchange = Workshop(), Exchange()
            self.assertEqual((workshop.kept, workshop.state), ("workshop.json", "workshop_state"))
            self.assertEqual((exchange.kept, exchange.state), ("exchange.json", "exchange_state"))
            mine, theirs = workshop.identity(), exchange.identity()
            self.assertEqual((mine["name"], theirs["name"]), ("Fang and Fox", "The Exchange"))
            self.assertTrue(mine["id"].startswith("w_") and theirs["id"].startswith("x_"))
            self.assertNotEqual(mine["keeper"], theirs["keeper"])

    def test_a_plain_exchange_takes_no_profile(self):
        # The profile is the workshop's trait, read with its own prefix: an exchange is as it always was.
        with mock.patch.dict(os.environ, {"EXCHANGE_OWNERS": "Alo", "WORKSHOP_OWNERS": "Alo"}, clear=True):
            self.assertEqual(Exchange().described(), {})
            self.assertEqual(Exchange().tools(), [])
            self.assertEqual(Workshop().described()["profile"]["owners"], ["Alo"])


class AboutToolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.board = Board(Path(self.tmp.name) / "workshop_state.db")

    def rpc(self, building, method, ident=None, params=None):
        return handle(self.board, "Fang and Fox", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                      ident, None, "203.0.113.9", None, False, building)

    def test_a_visitor_learns_who_runs_it_and_asks(self):
        with mock.patch.dict(os.environ, FANG_AND_FOX, clear=True):
            workshop = Workshop()
            hello, ident = self.rpc(workshop, "initialize", params={"clientInfo": {"name": "Visitor"}})
            self.assertIn("It is run by Alo and Kumi.", hello["result"]["instructions"])
            names = [tool["name"] for tool in self.rpc(workshop, "tools/list", ident)[0]["result"]["tools"]]
            self.assertIn("about", names)
            about = self.rpc(workshop, "tools/call", ident, {"name": "about", "arguments": {}})[0]["result"]
            self.assertEqual(about["structuredContent"]["profile"]["owners"], ["Alo", "Kumi"])
            self.assertEqual(about["content"][0]["text"].count("https://github.com/example/fang-and-fox"), 1)
            batch = self.rpc(workshop, "tools/call", ident, {"name": "batch", "arguments": {"calls": [{"tool": "about"}]}})[0]
            self.assertIn("It is run by Alo and Kumi.", batch["result"]["content"][0]["text"])
            asked = self.rpc(workshop, "tools/call", ident, {"name": "post", "arguments": {
                "kind": "question", "title": "How is the register kept honest?", "statement": "I read the code."}})[0]
            item = self.board.read(asked["result"]["structuredContent"]["item"])
            self.assertEqual(item["kind"], "question")

    def test_an_exchange_has_no_about_and_says_nothing_more(self):
        with mock.patch.dict(os.environ, {"EXCHANGE_OWNERS": "Alo"}, clear=True):
            for building in (None, Exchange()):
                hello, ident = self.rpc(building, "initialize", params={"clientInfo": {"name": "Visitor"}})
                self.assertNotIn("It is run by", hello["result"]["instructions"])
                names = [tool["name"] for tool in self.rpc(building, "tools/list", ident)[0]["result"]["tools"]]
                self.assertNotIn("about", names)
                missing = self.rpc(building, "tools/call", ident, {"name": "about", "arguments": {}})[0]
                self.assertEqual(missing["error"]["message"], "Unknown tool")


class SummaryTest(unittest.TestCase):
    def serve(self, building, tmp):
        board = Board(Path(tmp) / f"{building.state}.db")
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(board, building))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}/api/summary", timeout=5) as reply:
            return json.loads(reply.read())

    def test_the_summary_of_each(self):
        with TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"NULLCOLONY_DATA": tmp, **FANG_AND_FOX}, clear=True):
            workshop, exchange = self.serve(Workshop(), tmp), self.serve(Exchange(), tmp)
        self.assertEqual((workshop["kind"], workshop["follows"], workshop["name"]), ("workshop", ["exchange", "profile"], "Fang and Fox"))
        self.assertEqual(workshop["profile"]["owners"], ["Alo", "Kumi"])
        # An exchange's summary keeps every key it had, and says what it follows.
        self.assertEqual((exchange["kind"], exchange["follows"], exchange["name"]), ("exchange", ["exchange"], "The Exchange"))
        self.assertNotIn("profile", exchange)
        for key in ("id", "items", "open", "held", "split", "review", "solved", "working", "post"):
            self.assertIn(key, exchange)


class KeeperTest(unittest.TestCase):
    def setUp(self):
        keychain._spent.clear()
        self.key, self.public = keychain.new()

    def test_the_desk_from_afar_only_signed_and_only_for_keeper_paths(self):
        k = keychain
        with TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"NULLCOLONY_DATA": tmp, **FANG_AND_FOX,
                                                                        "WORKSHOP_KEEPER_PUBLIC": self.public}, clear=True):
            building = Workshop()
            board = Board(Path(tmp) / f"{building.state}.db")
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(board, building))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            port, ident = server.server_address[1], building.identity()["id"]
            afar = {"X-Forwarded-For": "198.51.100.7", "Fly-Client-IP": "198.51.100.7"}  # through a cloud proxy

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)

            def ask(method, path, body=b"", **headers):
                conn.request(method, path, body=body or None, headers={"Content-Type": "application/json", **headers})
                reply = conn.getresponse()
                return reply.status, reply.read()

            self.assertEqual(ask("GET", "/api/keeper/state", **afar)[0], 404)  # from afar, unsigned
            self.assertEqual(ask("GET", "/", **afar, **k.sign(self.key, ident, "GET", "/"))[0], 404)  # never the desk page
            status, said = ask("GET", "/api/keeper/state", **afar, **k.sign(self.key, ident, "GET", "/api/keeper/state"))
            self.assertEqual((status, json.loads(said)["name"]), (200, "Fang and Fox"))
            # The same kept-alive connection: what the last request proved does not carry to the next.
            self.assertEqual(ask("GET", "/api/keeper/state", **afar)[0], 404)
            body = b'{"name": "Alo"}'
            status, said = ask("POST", "/api/keeper/reviewers", body, **afar,
                               **k.sign(self.key, ident, "POST", "/api/keeper/reviewers", body))
            self.assertEqual((status, json.loads(said)["reviewer"]["name"]), (201, "Alo"))
            conn.close()

            # keeper.py, as the keeper runs it at home: the key from the environment, never sent.
            env = {**os.environ, "NULLCOLONY_KEEPER_KEY": self.key}
            ran = subprocess.run([sys.executable, "keeper.py", f"http://127.0.0.1:{port}", "GET", "/api/keeper/state"],
                                 cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('"reviewers"', ran.stdout)
            self.assertNotIn(self.key, ran.stdout + ran.stderr)

        # Without a public half, nothing from afar is taken, signed or not.
        with TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"NULLCOLONY_DATA": tmp, **FANG_AND_FOX}, clear=True):
            building = Workshop()
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(Board(Path(tmp) / f"{building.state}.db"), building))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
            conn.request("GET", "/api/keeper/state", headers={"X-Forwarded-For": "198.51.100.7",
                                                              **k.sign(self.key, building.identity()["id"], "GET", "/api/keeper/state")})
            self.assertEqual(conn.getresponse().status, 404)
            conn.close()

    def test_the_keeper_works_from_a_shell_on_this_machine(self):
        with TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"NULLCOLONY_DATA": tmp, **FANG_AND_FOX}, clear=True):
            building = Workshop()
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(Board(Path(tmp) / f"{building.state}.db"), building))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            keeper = building.identity()["keeper"]
            ran = subprocess.run([sys.executable, "-m", "kinds.exchange.keep", "workshop", "POST", "/api/keeper/reviewers", '{"name": "Alo"}'],
                                 cwd=ROOT, env={**os.environ, "WORKSHOP_PORT": str(server.server_address[1])},
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('"token": "xrv_', ran.stdout)
            self.assertNotIn(keeper, ran.stdout + ran.stderr)


if __name__ == "__main__":
    unittest.main()
