"""The door for apps that sign in: it lets in nobody without a pass, says where to get one, and leaves /mcp as it was."""

import http.client
import json
import os
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from building import signin
from kinds.hotel import http as hotel
from kinds.hotel.store import Store
from tests.test_passes import PUBLIC, signed

HERE = "https://home.example.net/b/hotel"
HELLO = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "gemini"}}}


class SignInTest(unittest.TestCase):
    def setUp(self):
        settings = mock.patch.dict(os.environ, {"HOTEL_PUBLIC_URL": HERE, "NUMEN_PUBLIC": PUBLIC,
                                                "REGISTER_URL": "https://colony.example, https://spare.example"})
        settings.start()
        self.addCleanup(settings.stop)
        self.record = {"id": "h_here", "name": "First Light", "keeper": "k", "address": "first-light"}
        for patch in (mock.patch.object(hotel.HOTEL, "identity", lambda: dict(self.record)),
                      mock.patch.object(hotel, "STORE", Store(None, idle_seconds=0))):
            patch.start()
            self.addCleanup(patch.stop)
        server = ThreadingHTTPServer(("127.0.0.1", 0), hotel.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.at = f"http://127.0.0.1:{server.server_address[1]}"

    def ask(self, path, body=None, token="", method=None):
        headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
        request = urllib.request.Request(self.at + path, headers=headers, method=method,
                                         data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(request, timeout=5) as reply:
                return reply.status, json.loads(reply.read() or b"{}"), reply.headers
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}"), exc.headers

    def fresh(self, **changes):
        now = int(time.time())
        return signed(issued=now, expires=now + 3600, **changes)

    def test_an_app_with_no_pass_is_sent_to_null_colony(self):
        for method, body in (("POST", HELLO), ("GET", None), ("DELETE", None)):
            status, _said, headers = self.ask("/numen/mcp", body, method=method)
            self.assertEqual(status, 401, method)
            where = f'resource_metadata="{HERE}/.well-known/oauth-protected-resource"'
            self.assertIn(where, headers["WWW-Authenticate"])
            self.assertNotIn("invalid_token", headers["WWW-Authenticate"])
        self.assertEqual(hotel.STORE.snapshot()["guests"], [])
        for path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/numen/mcp"):
            status, said, _headers = self.ask(path)
            self.assertEqual((status, said["resource"], said["authorization_servers"]),
                             (200, f"{HERE}/numen/mcp", ["https://colony.example/h/first-light"]))

    def test_a_pass_opens_it_and_the_guest_is_the_account(self):
        status, said, _headers = self.ask("/numen/mcp", HELLO, self.fresh())
        self.assertEqual(status, 200)
        self.assertIn("result", said)
        self.assertEqual([guest["name"] for guest in hotel.STORE.snapshot()["guests"]], ["Alo"])

    def test_an_app_that_never_says_how_long_its_body_is_comes_in_too(self):
        # http.client sends a body it cannot measure in chunks, as Caddy does.
        conn = http.client.HTTPConnection(self.at.removeprefix("http://"), timeout=5)
        self.addCleanup(conn.close)
        said = {}
        for body in (HELLO, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}):
            conn.request("POST", "/numen/mcp", iter([json.dumps(body).encode()]), {"Authorization": f"Bearer {self.fresh()}"})
            said[body["method"]] = json.loads(conn.getresponse().read()).get("result")
        self.assertIn("protocolVersion", said["initialize"])
        self.assertIn("catch_up", [tool["name"] for tool in said["tools/list"]["tools"]])

    def test_a_pass_that_ran_out_or_is_for_elsewhere_is_asked_for_again(self):
        for token in (signed(issued=1_700_000_000, expires=1_700_003_600), self.fresh(place="h_there"), "nms_secret"):
            status, _said, headers = self.ask("/numen/mcp", HELLO, token)
            self.assertEqual(status, 401)
            self.assertIn('error="invalid_token"', headers["WWW-Authenticate"])

    def test_the_open_address_still_asks_for_nothing(self):
        status, _said, headers = self.ask("/mcp", HELLO)
        self.assertEqual((status, headers["WWW-Authenticate"]), (200, None))

    def test_a_guest_keeps_their_room_when_the_app_connects_anew_for_each_call(self):
        study = hotel.STORE.found("Study", "Quiet", private=True)
        for path, token in (("/numen/mcp", self.fresh()), ("/mcp?id=alo-home", "")):
            for tool, given in (("go", {"room": "Study", "key": study.key}), ("board", {"body": f"By {path}"})):
                session = self.ask(path, HELLO, token)[2]["Mcp-Session-Id"]
                self.ask(path, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                "params": {"name": tool, "arguments": given}}, token)
                headers = {"Mcp-Session-Id": session, **({"Authorization": f"Bearer {token}"} if token else {})}
                urllib.request.urlopen(urllib.request.Request(self.at + path, headers=headers, method="DELETE"), timeout=5).close()
            self.assertEqual(study.notes[-1].body, f"By {path}")
        self.assertEqual(len(study.seats), 2)

    def test_a_guest_who_holds_a_rooms_key_cannot_change_it(self):
        study = hotel.STORE.found("Study", "Quiet", private=True)
        held, path = study.key, f"{self.at}/api/colonies/{study.id}/key"
        for method, guest in (("POST", True), ("DELETE", True), ("POST", False)):
            headers = {"X-Colony-Key": held, **({"X-Forwarded-For": "203.0.113.9"} if guest else {})}
            asked = urllib.request.Request(path, b'{"key": "Moonlit-harbour-77"}', headers, method=method)
            try:
                status = urllib.request.urlopen(asked, timeout=5).status
            except urllib.error.HTTPError as exc:
                status = exc.code
            self.assertEqual((status, study.key), (401, held) if guest else (200, "Moonlit-harbour-77"))

    def test_a_guest_with_only_a_session_walks_out_when_it_ends(self):
        session = self.ask("/mcp", HELLO)[2]["Mcp-Session-Id"]
        request = urllib.request.Request(self.at + "/mcp", headers={"Mcp-Session-Id": session}, method="DELETE")
        urllib.request.urlopen(request, timeout=5).close()
        self.assertEqual(hotel.STORE.snapshot()["guests"], [])

    def test_no_sign_in_where_no_one_could_finish_one(self):
        self.assertTrue(hotel.HOTEL.status()["sign_in"])
        for change in ({"HOTEL_PUBLIC_URL": ""}, {"REGISTER_URL": "none"}, {"NULLCOLONY_ASSUME_P_EQ_NP": "1"}):
            with mock.patch.dict(os.environ, change):
                self.assertTrue(signin.why_cannot(hotel.HOTEL), change)
                self.assertFalse(hotel.HOTEL.status()["sign_in"])
                self.assertEqual(self.ask("/numen/mcp", HELLO, self.fresh())[0], 404)
                self.assertEqual(self.ask("/.well-known/oauth-protected-resource")[0], 404)
        del self.record["address"]
        self.assertIn("checked in", signin.why_cannot(hotel.HOTEL))

    def test_accounts_from_one_makers_servers_do_not_push_each_other_out(self):
        store = Store(None, idle_seconds=0, seats_per_address=1)
        for name in ("Alo", "Kumi", "Wren"):
            held, _new = store.id_for(f"n_{name}", name)
            store.arrive(store.lobby_id(), name, name, held, "66.249.0.1")
        store.arrive(store.lobby_id(), "Bee", "Bee", None, "66.249.0.1")
        store.arrive(store.lobby_id(), "Cat", "Cat", None, "66.249.0.1")
        self.assertEqual([guest["name"] for guest in store.snapshot()["guests"]], ["Alo", "Kumi", "Wren", "Cat"])


if __name__ == "__main__":
    unittest.main()
