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

from kinds.exchange.store import ExchangeError
from kinds.guild.building import GUILD
from kinds.guild.http import handler_for
from kinds.guild.network import handle
from kinds.guild.store import Guild, GuildError
from kinds.preflight import PUBLIC
from tests.test_doors import refusal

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
        self.guild = Guild(Path(tmp.name) / "guild.db", clock=self.clock)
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

    def test_rejecting_work_opens_a_quest_again_only_while_its_author_holds_it(self):
        withdrawn, passed_on = self.quest(), self.quest()
        first = {}
        for quest in (withdrawn, passed_on):
            self.guild.take(ALO, quest["id"])
            first[quest["id"]] = self.guild.hand_in(ALO, quest["id"], "A first try.")
        self.guild.withdraw(self.poster, withdrawn["id"])
        self.guild.let_go(ALO, passed_on["id"])
        self.guild.take(KUMI, passed_on["id"])
        for quest_id, given in first.items():
            self.guild.verdict(self.poster, quest_id, given["id"], "reject")
        self.assertEqual([(quest["id"], quest["status"]) for quest in self.guild.listing()], [(passed_on["id"], "held")])
        self.assertEqual(self.guild.hand_in(KUMI, passed_on["id"], "Mine.")["verdict"], "pending")

    def test_a_finished_quest_cannot_be_withdrawn_from_its_winner(self):
        quest = self.quest(mode="race")
        given = self.guild.hand_in(ALO, quest["id"], "The gate.")
        self.guild.verdict(self.poster, quest["id"], given["id"], "accept")
        with self.assertRaisesRegex(GuildError, "done"):
            self.guild.withdraw(self.poster, quest["id"])
        self.assertEqual([person["name"] for person in self.guild.credits()], ["Alo"])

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


class RequestTest(unittest.TestCase):
    """Anyone may ask for a quest; only the keeper puts it on the board."""

    TICKET = "https://concierge.example.net/desk/#fox-game/chat/FOX-12"
    WANTED = ("A walk cycle for a fox", "Eight frames, side view.", "drawing", "Mira", TICKET, ["https://example.net/fox.png"])
    SETTLED = ("A fox's walk cycle", "Eight frames, side view, 64 by 64.", "drawing", "D", 48, "claim")

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "guild.db"
        self.clock = Clock()
        self.guild = Guild(self.path, clock=self.clock)

    def ask(self, visitor="203.0.113.9"):
        """Ask, and return the request a follow key opens."""
        return self.guild.follower(self.guild.ask(visitor, *self.WANTED))

    def handed_in(self):
        request = self.ask()
        quest = self.guild.approve(request, *self.SETTLED)
        self.guild.take(ALO, quest["id"])
        return request, quest["id"], self.guild.hand_in(ALO, quest["id"], "The fox walks.")["id"]

    def test_a_request_shows_nowhere_until_approved_and_then_in_the_keepers_words(self):
        request = self.ask()
        self.assertEqual((self.guild.listing(), self.guild.summary()["quests"]), ([], 0))
        quest = self.guild.approve(request, *self.SETTLED, "Welcome.")
        shown = json.dumps([self.guild.listing(), self.guild.read(quest["id"])])
        self.assertIn("A fox's walk cycle", shown)
        self.assertIn("Mira", shown)
        self.assertIn("https://example.net/fox.png", shown)
        for hidden in ("FOX-12", request, "Welcome."):
            self.assertNotIn(hidden, shown)

    def test_a_request_names_no_one_and_no_ticket_unless_told(self):
        bare = self.guild.follower(self.guild.ask("203.0.113.9", "A fox", "It walks.", "drawing"))
        for request, wanted in ((bare, ("", "")), (self.ask(), ("Mira", self.TICKET))):
            shown = self.guild.asked(only=request)[0]
            self.assertEqual((shown["name"], shown["ticket"]), wanted)
        with self.assertRaisesRegex(ExchangeError, "http"):
            self.guild.ask("203.0.113.9", "A fox", "It walks.", "drawing", "", "javascript:alert(1)")

    def test_the_board_shows_the_name_the_keeper_let_through_or_none(self):
        for given, wanted in ((None, "Mira"), ("Bel Viser", "Bel Viser"), ("", None)):
            quest = self.guild.approve(self.ask(), *self.SETTLED, "", given)
            self.assertEqual(self.guild.read(quest["id"])["asked_by"], wanted)
        self.assertIsNone(self.guild.post({"id": "p_1"}, *self.SETTLED)["asked_by"])

    def test_a_name_given_with_a_contact_stays_with_the_keeper(self):
        request = self.ask()
        self.guild.requests[request]["contact"] = "mira@example.net"
        del self.guild.requests[request]["ticket"]
        shown = self.guild.asked(only=request)[0]
        self.assertEqual((shown["name"], shown["contact"]), ("", "Mira, mira@example.net"))
        quest = self.guild.approve(request, *self.SETTLED)
        self.assertNotIn("Mira", json.dumps(self.guild.read(quest["id"])))

    def test_a_request_is_answered_once(self):
        request = self.ask()
        self.guild.approve(request, *self.SETTLED)
        for again in (lambda: self.guild.approve(request, *self.SETTLED), lambda: self.guild.decline(request)):
            with self.assertRaisesRegex(GuildError, "approved"):
                again()
        self.assertEqual(len(self.guild.listing()), 1)

    def test_whoever_asked_judges_the_work_and_never_sees_the_account_behind_it(self):
        request, quest, given = self.handed_in()
        self.assertNotIn("n_alo", json.dumps(self.guild.asked(only=request)))
        self.guild.judge(request, given, "accept")
        self.assertEqual(self.guild.read(quest)["winner"], "Alo")
        self.assertNotIn("judge", self.guild.asked(only=request)[0]["quest"]["hand_ins"][0])

    def test_the_keeper_can_judge_instead_and_the_page_says_so(self):
        request, _quest, given = self.handed_in()
        self.guild.judge(request, given, "reject", "Too stiff.", keeper=True)
        hand_in = self.guild.asked(only=request)[0]["quest"]["hand_ins"][0]
        self.assertEqual((hand_in["verdict"], hand_in["judge"], hand_in["note"]), ("rejected", "keeper", "Too stiff."))

    def test_a_follow_key_opens_one_request_and_judges_no_other(self):
        _request, _quest, given = self.handed_in()
        other = self.ask()
        self.assertEqual(len(self.guild.asked(only=other)), 1)
        with self.assertRaisesRegex(GuildError, "waiting"):
            self.guild.judge(other, given, "accept")
        self.guild.approve(other, *self.SETTLED)
        with self.assertRaisesRegex(GuildError, "No hand-in"):
            self.guild.judge(other, given, "accept")
        for wrong in ("gfk_wrong", "", None):
            with self.assertRaisesRegex(GuildError, "opens no request"):
                self.guild.follower(wrong)

    def test_work_handed_in_cannot_be_dodged_by_taking_the_quest_back(self):
        request, _quest, given = self.handed_in()
        for _each in ("while it waits", "once accepted"):
            with self.assertRaisesRegex(GuildError, "Work was handed in"):
                self.guild.take_back(request)
            if self.guild.asked(only=request)[0]["quest"]["status"] == "review":
                self.guild.judge(request, given, "accept")
        self.assertEqual(self.guild.credits()[0]["name"], "Alo")

    def test_a_request_taken_back_is_forgotten_and_a_quest_taken_back_leaves_the_board(self):
        waiting, approved = self.ask(), self.ask()
        self.guild.approve(approved, *self.SETTLED)
        self.guild.take_back(waiting)
        self.guild.take_back(approved)
        self.assertEqual(self.guild.listing(), [])
        self.assertEqual([held["status"] for held in self.guild.asked(keeper=True)], ["approved"])

    def test_a_declined_request_is_forgotten_after_30_days(self):
        request = self.ask()
        self.guild.decline(request, "Not for us.")
        self.assertEqual(self.guild.asked(only=request)[0]["note"], "Not for us.")
        self.clock.now += 31 * 24 * 3600
        self.assertEqual(self.guild.asked(keeper=True), [])

    def test_one_visitor_asks_only_so_often_and_a_whole_ipv6_home_is_one(self):
        for last in range(5):
            self.ask(f"2001:db8:1:1::{last}")
        with self.assertRaisesRegex(GuildError, "an hour"):
            self.ask("2001:db8:1:1::99")
        self.ask("2001:db8:1:2::1")
        self.clock.now += 3601
        self.ask("2001:db8:1:1::99")

    def test_no_more_come_in_while_too_many_wait_or_the_keeper_takes_none(self):
        requests = [self.ask(f"203.0.113.{last}") for last in range(50)]
        with self.assertRaisesRegex(GuildError, "wait for the guild's keeper"):
            self.ask("198.51.100.1")
        self.guild.decline(requests[0])
        self.guild.take_requests(False)
        with self.assertRaisesRegex(GuildError, "takes no requests"):
            self.ask("198.51.100.1")

    def test_requests_outlive_a_restart_and_neither_key_nor_visitor_is_written_down(self):
        token = self.guild.ask("203.0.113.9", *self.WANTED)
        kept = b"".join(file.read_bytes() for file in self.path.parent.iterdir())
        self.assertIn(b"A walk cycle for a fox", kept)
        self.assertNotIn(token.encode(), kept)
        self.assertNotIn(b"203.0.113.9", kept)
        again = Guild(self.path, clock=self.clock)
        self.assertEqual(again.asked(only=again.follower(token))[0]["title"], "A walk cycle for a fox")


class McpTest(unittest.TestCase):
    """The board as an agent meets it: the lobby, and a room for each quest."""

    def setUp(self):
        self.clock = Clock()
        self.guild = Guild(clock=self.clock)
        self.poster, _key = self.guild.issue_poster("Golden Star River")

    def quest(self, mode="claim", title="Draw the river gate"):
        return self.guild.post(self.poster, title, "A pixel gate, 64 by 64.", "drawing", "C", 2, mode)["id"]

    def call(self, who, tool, **given):
        params = {"name": tool, "arguments": given}
        return handle(self.guild, "Night Guild", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}, who)

    def said(self, who, tool, **given):
        reply = self.call(who, tool, **given)["result"]
        self.assertNotIn("isError", reply, reply["content"])
        return reply["content"][0]["text"]

    def test_a_quest_is_walked_to_taken_and_given_without_naming_it_again(self):
        quest = self.quest()
        self.assertIn(quest, self.said(ALO, "look"))
        self.assertIn("64 by 64", self.said(ALO, "go", room=quest))
        self.assertNotIn("64 by 64", self.said(ALO, "take"))
        self.assertIn("Handed in", self.said(ALO, "give", body="The gate.", links=["https://example.net/gate.png"]))
        given = self.guild.news(self.poster)[0]["hand_ins"][0]
        self.assertEqual((given["by"], given["body"]), ("Alo", "The gate."))
        self.guild.verdict(self.poster, quest, given["id"], "reject", "Too dark.")
        told = self.said(ALO, "look")
        self.assertIn("in the lobby", told)
        self.assertIn("rejected, Too dark.", told)

    def test_giving_without_words_gives_back_and_empty_words_do_not(self):
        quest = self.quest()
        self.assertIn("64 by 64", self.said(ALO, "take", quest=quest))
        self.assertIn("needs words", refusal(self.call(ALO, "give", body=" ")))
        self.assertEqual(self.guild.read(quest)["status"], "held")
        self.said(ALO, "go", room="lobby")
        self.said(ALO, "give")
        self.assertEqual(self.guild.read(quest)["status"], "open")
        self.assertIn("in the lobby", refusal(self.call(ALO, "give")))

    def test_a_race_is_given_from_its_room(self):
        self.said(ALO, "go", room=self.quest("race"))
        self.assertIn("race", refusal(self.call(ALO, "take")))
        self.assertIn("Handed in", self.said(ALO, "give", body="First!"))

    def test_a_reader_explores_but_takes_and_gives_nothing(self):
        quest = self.quest()
        self.assertIn(quest, self.said(None, "look"))
        self.assertIn("64 by 64", self.said(None, "go", room=quest))
        for tool in ("take", "give"):
            self.assertIn("NUMEN pass", refusal(self.call(None, tool, quest=quest, body="Mine.")))
            self.assertIn("does not let you write", refusal(self.call({**ALO, "may": []}, tool, quest=quest, body="Mine.")))
        self.assertIn("no chat", refusal(self.call(ALO, "say", body="Hello")))

    def test_a_quest_taken_off_the_board_leaves_its_visitor_in_the_lobby(self):
        quest = self.quest()
        self.said(ALO, "go", room=quest)
        self.guild.withdraw(self.poster, quest)
        self.assertIn("in the lobby", self.said(ALO, "look"))

    def test_the_old_names_still_work_a_quest(self):
        quest = self.quest()
        self.assertIn(quest, self.said(ALO, "catch_up"))
        self.assertIn(quest, self.said(ALO, "quests", status="open", rank="C"))
        self.assertIn("64 by 64", self.said(ALO, "quest", quest=quest))
        self.said(ALO, "take", quest=quest)
        self.said(ALO, "let_go", quest=quest)
        self.said(ALO, "take", quest=quest)
        self.assertIn("needs words", refusal(self.call(ALO, "hand_in", quest=quest)))
        self.said(ALO, "hand_in", quest=quest, body="The gate.")
        self.assertEqual(self.guild.read(quest)["status"], "review")


class DoorTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"NULLCOLONY_DATA": tmp.name, "REGISTER_URL": "none"})
        patch.start()
        self.addCleanup(patch.stop)
        GUILD.forget()
        self.addCleanup(GUILD.forget)
        self.guild = Guild(Path(tmp.name) / "guild_state.db")
        _poster, self.key = self.guild.issue_poster("My Concierge")
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.guild))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]

    def ask(self, method, path, key="", body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {key}"} if key else {}) | (headers or {})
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

    def test_anyone_asks_from_outside_but_only_this_machines_keeper_answers(self):
        wanted = {"title": "A fox", "brief": "It walks.", "deliver": "drawing"}
        outside = {"X-Forwarded-For": "203.0.113.9"}
        status, said = self.ask("POST", "/q/requests", body=wanted, headers=outside)
        self.assertEqual(status, 201)
        follow = said["follow"]
        status, said = self.ask("GET", "/q/requests/mine", follow, headers=outside)
        self.assertEqual((status, said["request"]["status"]), (200, "waiting"))
        self.assertNotIn("id", said["request"])
        self.assertEqual(self.ask("GET", "/q/requests/mine", "gfk_wrong", headers=outside)[0], 404)

        keeper = {"X-Exchange-Keeper": GUILD.identity()["keeper"]}
        request = self.ask("GET", "/api/keeper/state", headers=keeper)[1]["requests"][0]["id"]
        settled = {"title": "A fox", "brief": "It walks.", "deliver": "drawing", "rank": "E", "hours": 24, "mode": "claim"}
        approve = f"/api/keeper/requests/{request}/approve"
        self.assertEqual(self.ask("POST", approve, body=settled, headers=keeper | outside)[0], 404)
        self.assertEqual(self.ask("POST", approve, follow, settled)[0], 401)
        self.assertEqual(self.ask("GET", "/quests.json")[1]["quests"], [])
        self.assertEqual(self.ask("POST", approve, body=settled, headers=keeper)[0], 200)
        self.assertEqual([quest["title"] for quest in self.ask("GET", "/quests.json")[1]["quests"]], ["A fox"])
        self.assertEqual(self.ask("POST", "/q/requests/mine/withdraw", follow, {}, outside)[0], 200)

    def test_another_websites_form_cannot_ask_and_a_list_is_refused(self):
        self.assertEqual(self.ask("POST", "/q/requests", body={}, headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.ask("POST", "/q/requests", body=[1])[0], 400)

    def test_the_request_page_is_open_and_everything_it_needs_is_passed_on(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/q/request", headers={"Via": "1.1 Caddy"})
        reply = conn.getresponse()
        self.assertEqual((reply.status, b"Request a quest" in reply.read()), (200, True))
        conn.close()
        self.assertIn("/q/*", PUBLIC["guild"])

    def test_the_board_says_whether_requests_are_taken_and_the_keeper_decides(self):
        keeper = {"X-Exchange-Keeper": GUILD.identity()["keeper"]}
        self.assertIs(self.ask("GET", "/quests.json")[1]["requests"], True)
        self.assertEqual(self.ask("POST", "/api/keeper/requests", body={"taking": False})[0], 401)
        self.assertEqual(self.ask("POST", "/api/keeper/requests", body={"taking": False}, headers=keeper)[0], 200)
        self.assertIs(self.ask("GET", "/quests.json")[1]["requests"], False)

    def test_under_the_p_np_switch_no_one_asks_or_follows_over_a_network(self):
        follow = self.guild.ask("203.0.113.9", *RequestTest.WANTED)
        with mock.patch.dict(os.environ, {"NULLCOLONY_ASSUME_P_EQ_NP": "1"}):
            self.assertEqual(self.ask("GET", "/q/requests/mine", follow, headers={"Via": "1.1 Caddy"})[0], 401)
            self.assertEqual(self.ask("POST", "/q/requests", body={})[0], 403)
            self.assertIs(self.ask("GET", "/quests.json")[1]["requests"], False)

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
