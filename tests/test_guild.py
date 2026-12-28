"""The guild's quest board: who may post, take, hand in and judge, and what the open board never shows."""

import http.client
import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from kinds.guild.building import GUILD
from kinds.guild.http import handler_for
from kinds.guild.store import Guild, GuildError

ALO = {"numen": "n_alo", "name": "Alo", "may": ["write"]}
KUMI = {"numen": "n_kumi", "name": "Kumi", "may": ["write"]}


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class BoardTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.clock = Clock()
        self.guild = Guild(Path(tmp.name) / "guild.json", clock=self.clock)
        self.poster, _key = self.guild.issue_poster("Golden Star River")

    def quest(self, mode="claim", hours=2, poster=None):
        return self.guild.post(poster or self.poster, "Draw the river gate", "A pixel gate, 64 by 64.", "drawing", "C", hours, mode)

    def test_the_open_board_shows_no_poster_no_account_and_no_hand_in_words(self):
        quest = self.quest(mode="race")
        self.guild.hand_in(ALO, quest["id"], "The gate, in three frames.", ["https://example.net/gate.png"])
        shown = json.dumps([self.guild.listing(), self.guild.read(quest["id"])])
        for hidden in (self.poster["id"], "n_alo", "three frames"):
            self.assertNotIn(hidden, shown)
        self.assertRegex(quest["id"], r"^q_[0-9a-f]{16}$")

    def test_a_claim_is_held_by_one_traveller_until_its_timeout(self):
        quest = self.quest()
        self.guild.take(ALO, quest["id"])
        with self.assertRaisesRegex(GuildError, "held"):
            self.guild.take(KUMI, quest["id"])
        with self.assertRaisesRegex(GuildError, "Take the quest first"):
            self.guild.hand_in(KUMI, quest["id"], "Mine instead.")
        self.clock.now += 2 * 3600
        self.assertEqual(self.guild.take(KUMI, quest["id"])["status"], "held")

    def test_a_rejected_claim_opens_again_and_an_accepted_one_credits_its_traveller(self):
        quest = self.quest()
        self.guild.take(ALO, quest["id"])
        first = self.guild.hand_in(ALO, quest["id"], "A first try.")
        self.guild.verdict(self.poster, quest["id"], first["id"], "reject", "Too dark.")
        self.assertEqual(self.guild.read(quest["id"])["status"], "open")
        self.guild.take(KUMI, quest["id"])
        second = self.guild.hand_in(KUMI, quest["id"], "Lighter.")
        self.guild.verdict(self.poster, quest["id"], second["id"], "accept")
        credited = [{"id": quest["id"], "title": "Draw the river gate", "rank": "C"}]
        self.assertEqual(self.guild.credits(), [{"name": "Kumi", "count": 1, "quests": credited}])

    def test_a_race_takes_many_hand_ins_and_the_first_accepted_wins(self):
        quest = self.quest(mode="race")
        with self.assertRaisesRegex(GuildError, "race"):
            self.guild.take(ALO, quest["id"])
        alo = self.guild.hand_in(ALO, quest["id"], "Alo's gate.")
        kumi = self.guild.hand_in(KUMI, quest["id"], "Kumi's gate.")
        self.guild.verdict(self.poster, quest["id"], kumi["id"], "accept")
        news = self.guild.news(self.poster)[0]
        self.assertEqual((news["status"], news["winner"]), ("done", "Kumi"))
        self.assertEqual({entry["id"]: entry["verdict"] for entry in news["hand_ins"]}, {alo["id"]: "race over", kumi["id"]: "accepted"})

    def test_a_race_that_ran_out_takes_no_more_hand_ins(self):
        quest = self.quest(mode="race", hours=1)
        self.clock.now += 3600
        with self.assertRaisesRegex(GuildError, "closed"):
            self.guild.hand_in(ALO, quest["id"], "Too late.")

    def test_a_poster_sees_and_judges_only_its_own_quests(self):
        quest = self.quest(mode="race")
        given = self.guild.hand_in(ALO, quest["id"], "A gate.")
        other, _key = self.guild.issue_poster("Someone else")
        self.assertEqual(self.guild.news(other), [])
        with self.assertRaisesRegex(GuildError, "No quest of yours"):
            self.guild.verdict(other, quest["id"], given["id"], "accept")


class DoorTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"NULLCOLONY_DATA": tmp.name, "REGISTER_URL": "none"})
        patch.start()
        self.addCleanup(patch.stop)
        GUILD.forget()
        self.addCleanup(GUILD.forget)
        self.guild = Guild(Path(tmp.name) / "guild_state.json")
        _poster, self.key = self.guild.issue_poster("My Concierge")
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.guild))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]

    def ask(self, method, path, key="", body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {key}"} if key else {})
        conn.request(method, path, json.dumps(body).encode() if body is not None else None, headers)
        reply = conn.getresponse()
        said = json.loads(reply.read() or b"{}")
        conn.close()
        return reply.status, said

    def test_only_a_poster_key_posts_and_the_quest_shows_on_the_open_board(self):
        quest = {"title": "Research river names", "brief": "Ten names.", "deliver": "research", "rank": "E", "hours": 24, "mode": "claim"}
        self.assertEqual(self.ask("POST", "/api/poster/quests", "gpk_wrong", quest)[0], 401)
        status, said = self.ask("POST", "/api/poster/quests", self.key, quest)
        self.assertEqual(status, 201)
        _status, board = self.ask("GET", "/quests.json")
        self.assertEqual([found["id"] for found in board["quests"]], [said["quest"]["id"]])

    def test_the_keepers_desk_opens_only_on_this_machine(self):
        for headers, wanted in (({}, 200), ({"X-Forwarded-For": "203.0.113.9"}, 404), ({"Via": "1.1 Caddy"}, 404)):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            conn.request("GET", "/", headers=headers)
            reply = conn.getresponse()
            page = reply.read()
            conn.close()
            self.assertEqual(reply.status, wanted, headers)
            self.assertEqual(b"keeper's desk" in page, wanted == 200)


if __name__ == "__main__":
    unittest.main()
