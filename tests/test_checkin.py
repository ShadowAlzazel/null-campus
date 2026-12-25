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
        secret = relay.new_secret()
        signed = relay.headers(secret, "198.51.100.7", "POST", "/mcp?id=g_1")

        def asked(headers, client="127.0.0.1", path="/mcp?id=g_1", method="POST"):
            return SimpleNamespace(headers=headers, client_address=(client, 1), path=path, command=method)

        self.assertEqual(relay.visitor(asked({**signed, "X-Forwarded-For": "203.0.113.1"}), secret), "198.51.100.7")
        # Forged, for another path, for another building, or stale: the connection's own word is used.
        forged = {**signed, relay.CLIENT: "192.0.2.99"}
        self.assertEqual(relay.visitor(asked({**forged, "X-Forwarded-For": "203.0.113.1"}), secret), "203.0.113.1")
        self.assertIsNone(relay.vouched(asked(signed, path="/api/enter"), secret))
        self.assertIsNone(relay.vouched(asked(signed), relay.new_secret()))
        with mock.patch.object(relay.time, "time", return_value=int(signed[relay.MOMENT]) + 600):
            self.assertIsNone(relay.vouched(asked(signed), secret))
        self.assertEqual(relay.visitor(asked({}), secret), "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
