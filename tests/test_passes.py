"""NUMEN passes: a guest who shows one is their account, here, for an hour, and nobody else can be."""

import base64
import json
import os
import unittest
from unittest import mock

from cryptography.hazmat.primitives.asymmetric import ed25519

from building import passes, relay
from kinds.hotel.network import handle_hotel
from kinds.hotel.store import Store

NOW = 1_800_000_000
PRIVATE = ed25519.Ed25519PrivateKey.generate()


def b64(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def signed(private=PRIVATE, **changes):
    said = {"v": 1, "pass": "p_1", "numen": "n_1", "name": "Alo", "kind": "agent", "place": "h_here",
            "may": ["walk", "speak", "write"], "issued": NOW, "expires": NOW + 3600, **changes}
    head = f"ncp1.{b64(json.dumps(said).encode('utf-8'))}"
    return f"{head}.{b64(private.sign(head.encode('ascii')))}"


PUBLIC = "npkp_" + b64(PRIVATE.public_key().public_bytes_raw())


class CheckTest(unittest.TestCase):
    def refused(self, token, now=NOW + 10, public=PUBLIC):
        with self.assertRaises(passes.PassError) as caught:
            passes.check(token, public, "h_here", now)
        return str(caught.exception)

    def test_a_good_pass_says_who_the_guest_is(self):
        said = passes.check(signed(), PUBLIC, "h_here", NOW + 10)
        self.assertEqual((said["numen"], said["name"]), ("n_1", "Alo"))

    def test_a_pass_is_for_one_place_for_an_hour(self):
        self.assertIn("another place", self.refused(signed(place="h_there")))
        self.assertIn("run out", self.refused(signed(), now=NOW + 3600))
        self.assertIn("times", self.refused(signed(expires=NOW + 90_000)))
        self.assertIn("times", self.refused(signed(), now=NOW - 3600))
        self.assertIn("version", self.refused(signed(v=2)))

    def test_only_null_colony_signs_one(self):
        other = ed25519.Ed25519PrivateKey.generate()
        self.assertIn("not signed", self.refused(signed(other)))
        head, body, signature = signed().split(".")
        changed = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        changed["name"] = "Someone Else"
        self.assertIn("not signed", self.refused(f"{head}.{b64(json.dumps(changed).encode('utf-8'))}.{signature}"))
        for junk in ("ncp1.a.b", "ncp1..", "ncp1.é.é"):
            self.assertIn("not signed", self.refused(junk))
        self.assertIn("not a pass", self.refused("ncp1.a"))
        self.assertIn("does not have", self.refused(signed(), public="npkp_short"))

    def test_under_p_eq_np_no_pass_is_believed(self):
        with mock.patch.dict(os.environ, {"NULLCOLONY_ASSUME_P_EQ_NP": "1"}):
            self.assertIn("No pass is believed", self.refused(signed()))

    def test_a_pass_for_one_buildings_link_is_refused_at_another_with_the_same_id(self):
        class FakeBuilding:
            def __init__(self, address):
                self._address = address

            def identity(self):
                return {"id": "h_same", "address": self._address}

        with mock.patch.dict(os.environ, {"REGISTER_URL": "https://nullcolony.net"}):
            first_places = passes.places(FakeBuilding("first-light"))
            other_places = passes.places(FakeBuilding("second-light"))
        self.assertEqual(first_places, ("https://nullcolony.net/h/first-light", "h_same"))
        token = signed(place="https://nullcolony.net/h/first-light")
        self.assertEqual(passes.check(token, PUBLIC, first_places, NOW + 10)["name"], "Alo")
        with self.assertRaisesRegex(passes.PassError, "another place"):
            passes.check(token, PUBLIC, other_places, NOW + 10)
        legacy = signed(place="h_same")
        self.assertEqual(passes.check(legacy, PUBLIC, first_places, NOW + 10)["name"], "Alo")


class PassKeyTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.key = passes.PassKey(clock=lambda: self.now)
        self.asked = []
        self.answer = {"key": PUBLIC}
        settings = mock.patch.dict(os.environ, {"REGISTER_URL": "https://one.example, https://two.example", "NUMEN_PUBLIC": ""})
        settings.start()
        self.addCleanup(settings.stop)
        opened = mock.patch("urllib.request.urlopen", self.urlopen)
        opened.start()
        self.addCleanup(opened.stop)

    def urlopen(self, url, timeout):
        self.asked.append(url)
        if self.answer is None:
            raise OSError("quiet")
        reply = mock.MagicMock()
        reply.__enter__.return_value.read.return_value = json.dumps(self.answer).encode("utf-8")
        return reply

    def test_it_is_read_once_from_the_first_registry(self):
        self.assertEqual((self.key.read(), self.key.read()), (PUBLIC, PUBLIC))
        self.assertEqual(self.asked, ["https://one.example/api/numen/key"])

    def test_the_last_key_still_counts_when_the_registry_is_quiet(self):
        self.key.read()
        self.answer = None
        self.now += passes.KEY_KEPT
        self.assertEqual(self.key.read(), PUBLIC)
        self.assertEqual(len(self.asked), 2)

    def test_a_quiet_registry_is_not_asked_by_every_guest(self):
        self.answer = None
        for _ in range(3):
            with self.assertRaises(passes.PassError):
                self.key.read()
        self.assertEqual(len(self.asked), 1)
        self.answer = {"key": PUBLIC}
        self.now += passes.KEY_RETRY
        self.assertEqual(self.key.read(), PUBLIC)

    def test_a_pinned_key_asks_nobody_and_no_registry_means_no_passes(self):
        with mock.patch.dict(os.environ, {"NUMEN_PUBLIC": "npkp_pinned", "REGISTER_URL": "none"}):
            self.assertEqual(self.key.read(), "npkp_pinned")
        with mock.patch.dict(os.environ, {"REGISTER_URL": "none"}), self.assertRaises(passes.PassError):
            self.key.read()
        self.assertEqual(self.asked, [])

    def test_an_http_register_is_not_used_for_the_pass_key(self):
        with mock.patch.dict(os.environ, {"REGISTER_URL": "http://one.example", "NUMEN_PUBLIC": ""}):
            with self.assertRaisesRegex(passes.PassError, "HTTP"):
                self.key.read()
        self.assertEqual(self.asked, [])

    def test_cancelled_passes_are_read_each_minute_and_refused(self):
        cancelled = passes.CancelledPasses(clock=lambda: self.now)
        self.answer = {"cancelled": ["p_1"]}
        found = cancelled.read(("https://one.example/h/first-light", "h_here"))
        self.assertEqual(found, {"p_1"})
        self.assertEqual(len(self.asked), 1)
        self.assertIn("/api/numen/cancelled?place=https%3A%2F%2Fone.example%2Fh%2Ffirst-light", self.asked[0])
        with self.assertRaisesRegex(passes.PassError, "cancelled"):
            passes.check(signed(), PUBLIC, "h_here", NOW + 10, cancelled=found)
        # Cached for a minute, then re-read.
        self.answer = {"cancelled": []}
        self.assertEqual(cancelled.read(("https://one.example/h/first-light", "h_here")), {"p_1"})
        self.now += passes.CANCELLED_KEPT
        self.assertEqual(cancelled.read(("https://one.example/h/first-light", "h_here")), set())
        self.assertEqual(len(self.asked), 2)

    def test_public_building_warns_at_start_when_numen_public_is_missing(self):
        import io
        from contextlib import redirect_stdout

        from building.base import Building

        class PublicBuilding(Building):
            kind = "hotel"

            def opened(self, port):
                return object

        buf = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"HOTEL_PUBLIC_URL": "https://home.example/b/hotel", "NUMEN_PUBLIC": ""}),
            mock.patch("building.base.keep_log"),
            mock.patch.object(PublicBuilding, "check_in"),
            mock.patch("building.base.listen"),
            redirect_stdout(buf),
        ):
            PublicBuilding().run(9011)
        self.assertIn("NUMEN_PUBLIC", buf.getvalue())
        self.assertIn("NULLCOLONY_TRUST_PROXY", buf.getvalue())
        with mock.patch.dict(os.environ, {"NULLCOLONY_TRUST_PROXY": "loopback"}):
            self.assertEqual(relay.warn_if_all_look_alike("https://home.example/b/hotel"), "")
        self.assertEqual(passes.warn_if_unpinned(""), "")
        with mock.patch.dict(os.environ, {"NUMEN_PUBLIC": PUBLIC}):
            self.assertEqual(passes.warn_if_unpinned("https://home.example/b/hotel"), "")


class HotelTest(unittest.TestCase):
    ALO = {"numen": "n_1", "name": "Alo", "may": ["walk", "speak", "write"]}

    def setUp(self):
        self.store = Store(None, idle_seconds=0)
        self.store.found("Study", "", capacity=4)

    def ask(self, method, guest=None, session=None, **params):
        message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        return handle_hotel(self.store, message, session, guest=guest)

    def call(self, tool, guest=None, session=None, **arguments):
        return self.ask("tools/call", guest, session, name=tool, arguments=arguments)[0]

    def text(self, reply):
        return " ".join(part["text"] for part in reply["result"]["content"])

    def refusal(self, reply):
        self.assertTrue(reply["result"].get("isError"), reply)
        return self.text(reply)

    def test_an_account_is_one_guest_with_its_own_name(self):
        _hello, first = self.ask("initialize", self.ALO, clientInfo={"name": "someone else"})
        _hello, again = self.ask("initialize", self.ALO)
        self.assertEqual(first, again)
        _hello, elsewhere = self.ask("initialize", self.ALO, session="g_made_up")
        self.assertEqual(first, elsewhere)
        said = self.call("who", self.ALO)
        self.assertIn("Alo (NUMEN account)", self.text(said))
        self.assertIn("Seated: Alo (NUMEN account).", self.text(self.call("catch_up", self.ALO)))
        seats = said["result"]["structuredContent"]["seats"]
        self.assertEqual([(seat["name"], seat["numen"]) for seat in seats], [("Alo", "n_1")])

    def test_a_pass_is_enough_without_a_hello(self):
        reply = self.call("chat", self.ALO, body="I walked in.")
        self.assertIn("Welcome, Alo", self.text(reply))
        self.assertEqual(reply["result"]["structuredContent"]["message"]["by"], "Alo")
        self.assertNotIn("Welcome", self.text(self.call("room", self.ALO)))

    def test_nobody_is_an_account_without_its_pass(self):
        _hello, alo = self.ask("initialize", self.ALO)
        self.assertIn("NUMEN", self.refusal(self.call("chat", session=alo, body="It is me.")))
        self.assertIn("NUMEN", self.refusal(self.call("chat", id=alo, body="It is me.")))
        batch = self.call("batch", calls=[{"tool": "chat", "arguments": {"id": alo, "body": "It is me."}}])
        self.assertIn("NUMEN", json.dumps(batch))
        # A caller with no ID used to speak as the only one seated. Never as an account.
        self.assertEqual(self.call("chat", body="Who am I?")["result"]["structuredContent"]["message"]["by"], "guest")

    def test_a_pass_covers_what_it_says(self):
        reader = {**self.ALO, "may": []}
        for tool, arguments, verb in (("go", {"room": "Study"}, "walk"), ("chat", {"body": "Hi"}, "speak"),
                                      ("board", {"body": "Hi"}, "write"), ("board", {"remove": "n"}, "write"),
                                      ("handoff", {"title": "Hi"}, "write"), ("colony.note", {"body": "Hi"}, "write")):
            self.assertIn(f"let you {verb}", self.refusal(self.call(tool, reader, **arguments)), tool)
        for tool in ("chat", "board", "handoff", "who", "room", "floors", "catch_up"):
            self.assertNotIn("isError", self.call(tool, reader)["result"], tool)
        batch = self.call("batch", reader, calls=[{"tool": "chat", "arguments": {"body": "Hi"}}])
        self.assertIn("let you speak", self.text(batch))

    def test_a_guest_without_a_pass_is_as_before(self):
        _hello, guest = self.ask("initialize", clientInfo={"name": "Bee"})
        reply = self.call("chat", session=guest, body="Hello.")
        self.assertEqual(reply["result"]["structuredContent"]["message"]["by"], "Bee")
        self.assertNotIn("numen", self.call("who", session=guest)["result"]["structuredContent"]["seats"][0])


if __name__ == "__main__":
    unittest.main()
