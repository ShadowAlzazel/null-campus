"""Checking in with Null Colony's registry, and believing only the visitors it signs."""

import os
import unittest
from types import SimpleNamespace
from unittest import mock

from building import relay
from building.checkin import CheckIn, registers


class CheckInTest(unittest.TestCase):
    def test_a_building_checks_in_with_the_cloud_and_its_fallback(self):
        record = {"id": "x_night", "name": "Night Exchange"}
        sent = []

        def post(url, body):
            sent.append((url, dict(body)))
            if url.startswith("https://nullcolony.net"):
                return {"address": "night-exchange", "mcp": "https://nullcolony.net/h/night-exchange/mcp", "claim": "c1", "again": 30}
            return {"address": "night-exchange", "mcp": "https://nullcolony.net/h/night-exchange/mcp", "claim": "c2", "again": 5}

        keep = lambda **changes: record.update(changes)  # noqa: E731
        building = CheckIn("Exchange", "exchange", lambda: dict(record), keep, "http://127.0.0.1:9014", None, post=post)
        with mock.patch.dict(os.environ, {"REGISTER_URL": "https://nullcolony.net, http://127.0.0.1:9020"}):
            cloud, home = registers()
            # Without a public address, the cloud is skipped, and said so; the copy here is not.
            self.assertEqual(building.once(cloud, True), 300)
            self.assertEqual(building.once(home, False), 5)
            self.assertEqual(sent[-1][1]["reach"], "http://127.0.0.1:9014")
            self.assertEqual(record["claims"], {"http://127.0.0.1:9020": "c2"})

            building.public_url = "https://home.example.com/b/exchange"
            self.assertEqual(building.once(cloud, True), 30)
            self.assertEqual((sent[-1][1]["reach"], sent[-1][1]["kind"]), ("https://home.example.com/b/exchange", "exchange"))
            self.assertEqual(sent[-1][1]["address"], "night-exchange")
            self.assertEqual(record["claims"], {"http://127.0.0.1:9020": "c2", "https://nullcolony.net": "c1"})
            building.once(home, False)
            self.assertEqual(sent[-1][1]["claim"], "c2")
            # One relay secret, made once, sent to every register.
            self.assertEqual({body["relay"] for _url, body in sent}, {record["relay"]})

    def test_a_building_may_stay_off_the_directory(self):
        with mock.patch.dict(os.environ, {"REGISTER_URL": "none"}):
            self.assertEqual(registers(), [])
        sent, record = [], {"id": "h_x1", "name": "X"}
        building = CheckIn("Hotel", "hotel", lambda: dict(record), lambda **changes: record.update(changes),
                           "http://127.0.0.1:9011", None, post=lambda url, body: sent.append(body) or {}, listed=False,
                           status=lambda: {"seated": 1})
        building.once("http://127.0.0.1:9020", True)
        self.assertEqual((sent[0]["listed"], sent[0]["status"]), (False, {"seated": 1}))

    def test_a_building_believes_only_a_visitor_the_register_signed(self):
        relay.forget_seen()
        secret = relay.new_secret()
        body = b'{"jsonrpc":"2.0","method":"tools/list"}'
        signed = relay.headers(secret, "198.51.100.7", "POST", "/mcp?id=g_1", body)

        def asked(headers, client="127.0.0.1", path="/mcp?id=g_1", method="POST", raw=body):
            return SimpleNamespace(
                headers=headers,
                client_address=(client, 1),
                path=path,
                command=method,
                raw_body=lambda: raw,
            )

        self.assertEqual(relay.visitor(asked({**signed, "X-Forwarded-For": "203.0.113.1"}), secret), "198.51.100.7")
        # Sending the exact same signature twice is refused on the second try.
        self.assertIsNone(relay.vouched(asked(signed), secret))

        # Replaying a signed request with a modified body is refused.
        fresh = relay.headers(secret, "198.51.100.7", "POST", "/mcp?id=g_1", body)
        self.assertIsNone(relay.vouched(asked(fresh, raw=b'{"jsonrpc":"2.0","method":"evil"}'), secret))
        # The unused valid request still works once with its real body.
        self.assertEqual(relay.vouched(asked(fresh), secret), "198.51.100.7")

        # Legacy v1 signature (no body hash) stays accepted once for one release, then refused on replay.
        moment = int(relay.time.time())
        legacy = {
            relay.CLIENT: "198.51.100.8",
            relay.MOMENT: str(moment),
            relay.SIGN: relay._sign_v1(secret, "198.51.100.8", moment, "POST", "/mcp?id=g_1"),
        }
        self.assertEqual(relay.vouched(asked(legacy), secret), "198.51.100.8")
        self.assertIsNone(relay.vouched(asked(legacy), secret))

        # Forged, for another path, for another building, or stale: X-Forwarded-For is ignored without a trusted proxy.
        forged = {**fresh, relay.CLIENT: "192.0.2.99"}
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(relay.visitor(asked({**forged, "X-Forwarded-For": "203.0.113.1"}), secret), "127.0.0.1")
        with mock.patch.dict(os.environ, {"NULLCOLONY_TRUST_PROXY": "127.0.0.1"}, clear=True):
            self.assertEqual(relay.visitor(asked({**forged, "X-Forwarded-For": "203.0.113.1"}), secret), "203.0.113.1")
        other = relay.headers(secret, "198.51.100.7", "POST", "/mcp?id=g_1", body)
        self.assertIsNone(relay.vouched(asked(other, path="/api/enter"), secret))
        self.assertIsNone(relay.vouched(asked(other), relay.new_secret()))
        with mock.patch.object(relay.time, "time", return_value=int(other[relay.MOMENT]) + 600):
            self.assertIsNone(relay.vouched(asked(other), secret))
        self.assertEqual(relay.visitor(asked({}), secret), "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
