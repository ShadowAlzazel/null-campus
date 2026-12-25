"""The P = NP switch: one-time pads and MACs, and what a building stops believing."""

import http.client
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

from building import pnp, relay
from building.checkin import CheckIn

SWITCH = {pnp.ENV: "1"}


class MacTest(unittest.TestCase):
    def test_a_one_time_mac_tells_every_change(self):
        key = os.urandom(32)
        message = b'{"id":"h_far","reach":"https://far.example.com"}'
        given = pnp.tag(key, message)
        self.assertTrue(pnp.check(key, message, given))
        for changed in (message[:-1], message + b" ", message.replace(b"far", b"fax", 1), b"", b"\x00" * 15, b"\x00" * 16):
            self.assertFalse(pnp.check(key, changed, given), changed)
        self.assertFalse(pnp.check(os.urandom(32), message, given))
        # Blocks of zeros of different lengths are different messages.
        self.assertNotEqual(pnp.tag(key, b"\x00" * 15), pnp.tag(key, b"\x00" * 30))
        self.assertNotEqual(pnp.tag(key, b""), pnp.tag(key, b"\x00"))
        with self.assertRaises(ValueError):
            pnp.tag(b"short", message)

    def test_a_pad_is_used_once_on_each_side(self):
        with TemporaryDirectory() as tmp:
            made = pnp.make(Path(tmp) / "here.pad", 128)
            with self.assertRaises(FileExistsError):
                pnp.make(made, 128)
            there = Path(tmp) / "there.pad"
            there.write_bytes(made.read_bytes())
            sender, receiver = pnp.Pad(made), pnp.Pad(there)

            first = sender.sign({"id": "h_far", "name": "Far"})
            self.assertTrue(receiver.accept(first))
            self.assertFalse(receiver.accept(first), "heard again")
            self.assertFalse(receiver.accept({**first, "name": "Near"}), "changed on the way")

            # A message lost on the way does not stop the next: the receiver moves past it.
            sender.sign({"id": "h_far", "n": 2})
            third = sender.sign({"id": "h_far", "n": 3})
            self.assertTrue(receiver.accept(third))
            self.assertEqual(pnp.Pad(there).used(), 96)

            fourth = sender.sign({"id": "h_far", "n": 4})
            with self.assertRaises(ValueError):
                sender.sign({"id": "h_far", "n": 5})
            self.assertTrue(receiver.accept(fourth))
            self.assertEqual(receiver.left(), 0)

            # From a hardware source: exactly the bytes it gave, and never short.
            source = Path(tmp) / "dice.bin"
            source.write_bytes(bytes(range(64)))
            self.assertEqual(pnp.make(Path(tmp) / "dice.pad", 64, source).read_bytes(), bytes(range(64)))
            with self.assertRaises(ValueError):
                pnp.make(Path(tmp) / "short.pad", 65, source)


class SwitchedCheckInTest(unittest.TestCase):
    def test_a_building_sends_no_secret_and_spends_its_pad_only_on_a_change(self):
        with TemporaryDirectory() as tmp:
            pad = pnp.make(Path(tmp) / "home.example.net.pad", 4096)
            record = {"id": "h_far", "name": "Far Light", "claims": {"https://home.example.net": "old"}, "relay": "x" * 32}
            sent = []
            building = CheckIn("Hotel", "hotel", lambda: dict(record), lambda **changes: record.update(changes),
                               "http://127.0.0.1:9011", "https://far.example.com", pads=Path(tmp),
                               post=lambda _url, body: sent.append(dict(body)) or {"address": "far-light"})
            with mock.patch.dict(os.environ, SWITCH):
                for _ in range(3):
                    building.once("https://home.example.net", True)
                record["name"] = "Far Light Two"
                building.once("https://home.example.net", True)
            self.assertEqual([("pad" in body) for body in sent], [True, False, False, True])
            self.assertFalse(any("claim" in body or "relay" in body for body in sent))
            self.assertEqual(pnp.Pad(pad).used(), 2 * pnp.KEY_BYTES)


class SwitchedDoorsTest(unittest.TestCase):
    def test_no_signed_visitor_is_believed(self):
        secret = relay.new_secret()
        signed = relay.headers(secret, "198.51.100.7", "POST", "/mcp")
        asked = SimpleNamespace(headers=signed, client_address=("127.0.0.1", 1), path="/mcp", command="POST")
        self.assertEqual(relay.vouched(asked, secret), "198.51.100.7")
        with mock.patch.dict(os.environ, SWITCH):
            self.assertEqual(relay.headers(secret, "198.51.100.7", "POST", "/mcp"), {})
            self.assertIsNone(relay.vouched(asked, secret))

    def test_the_hotel_keeper_key_does_not_work_from_afar(self):
        from kinds.hotel import http as hotel
        from kinds.hotel.building import HOTEL

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.dict(os.environ, {"NULLCOLONY_DATA": tmp.name}):
            HOTEL.forget()
            self.addCleanup(HOTEL.forget)
            key = HOTEL.identity()["keeper"]
            server = ThreadingHTTPServer(("127.0.0.1", 0), hotel.Handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)

            def status(**headers):
                conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
                conn.request("GET", "/api/rooms", headers=headers)
                code = conn.getresponse().status
                conn.close()
                return code

            far = {"X-Forwarded-For": "203.0.113.9", "X-Keeper-Key": key}
            self.assertEqual(status(**far), 200)
            with mock.patch.dict(os.environ, SWITCH):
                self.assertEqual(status(**far), 401)
                self.assertEqual(status(), 200)


if __name__ == "__main__":
    unittest.main()
