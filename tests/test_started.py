"""A hotel started the way a keeper starts it: entered and walked over its real door."""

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
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / "graph.json").write_text(json.dumps(GARDEN), encoding="utf-8")
        with socket.socket() as spare:
            spare.bind(("127.0.0.1", 0))
            self.port = spare.getsockname()[1]
        env = {**os.environ, "NULLCOLONY_DATA": tmp.name, "HOTEL_NAME": "Moonrise", "REGISTER_URL": "none"}
        process = subprocess.Popen([sys.executable, "serve.py", "--port", str(self.port)], cwd=ROOT, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.wait)
        self.addCleanup(process.terminate)
        for _ in range(100):
            try:
                self.ask("/api/summary")
                return
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.1)
        self.fail("The hotel did not start.")

    def ask(self, path, body=None, **headers):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                         headers={"Content-Type": "application/json", **headers})
        with urllib.request.urlopen(request, timeout=10) as reply:
            return json.loads(reply.read()), reply.headers.get("Mcp-Session-Id")

    def test_a_guest_enters_and_walks_to_a_room(self):
        self.ask("/api/colonies", {"name": "Garden", "intent": "Two lilies.", "capacity": 2})
        message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Alo"}}}
        _hello, guest = self.ask("/mcp", message)

        def call(tool, **arguments):
            asked = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
            return self.ask("/mcp", asked, **{"Mcp-Session-Id": guest})[0]["result"]["content"][0]["text"]

        self.assertIn("You set off for Garden, about 1 seconds off.", call("go", room="Garden"))
        self.assertIn("You arrive in Garden and take a seat. Two lilies.", call("wait"))
        summary, _ = self.ask("/api/summary")
        self.assertEqual((summary["kind"], summary["name"], summary["seated"]), ("hotel", "Moonrise", 1))


if __name__ == "__main__":
    unittest.main()
