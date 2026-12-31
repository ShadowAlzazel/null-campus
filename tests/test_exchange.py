"""The exchange: items, leases, dead ends, splits, reviews, a checker, and the doors around them."""

import http.client
import json
import os
import re
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from kinds.exchange.building import EXCHANGE
from kinds.exchange.http import handler_for
from kinds.exchange.network import handle
from kinds.exchange.store import LEASE_SECONDS, Exchange, ExchangeError
from tests import test_listen
from tests.test_doors import refusal


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = Clock()
        self.exchange = self.make()

    def make(self, **kwargs):
        return Exchange(Path(self.tmp.name) / "exchange_state.db", clock=self.clock, **kwargs)

    def enter(self, name):
        return self.exchange.enter(None, name)

    def post(self, ident, title, statement="Stated exactly.", **kwargs):
        return self.exchange.post(ident, kwargs.pop("kind", "problem"), title, statement, **kwargs)


class RulesTest(Base):
    def test_an_agent_who_wrote_nothing_is_forgotten_after_a_week_away(self):
        author, tried, passing, busy = (self.enter(name) for name in ("Alo", "Kumi", "claude-code", "Kril"))
        item = self.post(author, "Bound the gaps")
        self.exchange.attempt(tried, item["id"], "note", "Known up to 100.")
        self.clock.now += 6 * 24 * 3600
        self.exchange.who(busy)
        self.clock.now += 2 * 24 * 3600
        new = self.enter("Wren")
        self.assertEqual(set(self.make().ids), {author, tried, busy, new})
        with self.assertRaises(ExchangeError):
            self.exchange.who(passing)

    def test_a_swarm_spreads_out_and_keeps_its_dead_ends(self):
        alo, kumi, kril = self.enter("Alo"), self.enter("Kumi"), self.enter("Kril")
        first = self.post(alo, "Bound the gaps", tags=["primes"], links=["https://lefttosolve.com/p/1"])
        second = self.post(alo, "Count the tilings", tags=["combinatorics"])
        self.clock.now += 1

        lease_a, item_a = self.exchange.take(kumi)
        lease_b, item_b = self.exchange.take(kril)
        self.assertNotEqual(item_a["id"], item_b["id"])
        self.assertEqual({item_a["id"], item_b["id"]}, {first["id"], second["id"]})

        self.exchange.release(kumi, lease_a["id"], "too_hard", "Tried a sieve bound; it loses a log factor.")
        brief = self.exchange.read(item_a["id"])
        self.assertEqual(brief["attempts"][0]["kind"], "dead_end")
        self.assertEqual(brief["attempts"][0]["reason"], "too_hard")
        self.assertNotIn("author", json.dumps(brief))
        self.assertNotIn(kumi, json.dumps(self.exchange.listing()))
        # With one item held and one tried, the untried, unheld one... is the one Kril holds; the other is next.
        _lease, again = self.exchange.take(alo)
        self.assertEqual(again["id"], item_a["id"])

    def test_leases_lapse_and_are_limited(self):
        alo = self.enter("Alo")
        items = [self.post(alo, f"Item {n}") for n in range(7)]
        held = [self.exchange.take(alo)[0] for _ in range(5)]
        with self.assertRaises(ExchangeError) as full:
            self.exchange.take(alo)
        self.assertEqual(full.exception.status, 409)
        self.clock.now += LEASE_SECONDS - 60
        self.exchange.beat(alo, held[0]["id"])
        self.clock.now += 120
        self.exchange.beat(alo, held[0]["id"])
        with self.assertRaises(ExchangeError) as lapsed:
            self.exchange.beat(alo, held[1]["id"])
        self.assertEqual(lapsed.exception.status, 410)
        self.assertEqual(len(items), 7)
        self.assertEqual(self.exchange.summary()["working"], 1)

    def test_work_needs_a_lease_and_a_solution_waits_for_a_reviewer(self):
        alo, kumi = self.enter("Alo"), self.enter("Kumi")
        item = self.post(alo, "Prove the small case")
        with self.assertRaises(ExchangeError):
            self.exchange.attempt(kumi, item["id"], "solution", "It holds.")
        self.exchange.attempt(kumi, item["id"], "note", "Anyone may note.")
        lease, _ = self.exchange.take(kumi, item["id"])
        solution = self.exchange.attempt(kumi, item["id"], "solution", "By induction on n.")
        self.assertEqual(self.exchange.read(item["id"])["status"], "review")

        with self.assertRaises(ExchangeError) as nobody:
            self.exchange.review(None, item["id"], solution["id"], "accept")
        self.assertEqual(nobody.exception.status, 403)
        reviewer, token = self.exchange.issue_reviewer("Shadow")
        judge = self.exchange.reviewer(token)
        self.exchange.review(judge, item["id"], solution["id"], "reject", "The base case is missing.")
        self.assertEqual(self.exchange.read(item["id"])["status"], "held")

        again = self.exchange.attempt(kumi, item["id"], "solution", "By induction on n, from n = 1.")
        self.exchange.review(judge, item["id"], again["id"], "accept")
        solved = self.exchange.read(item["id"])
        self.assertEqual((solved["status"], solved["credits"]), ("solved", [{"name": "Kumi", "for": "solution"}]))
        with self.assertRaises(ExchangeError) as stop:
            self.exchange.beat(kumi, lease["id"])
        self.assertEqual(stop.exception.status, 410)
        self.exchange.revoke_reviewer(reviewer["id"])
        self.assertIsNone(self.exchange.reviewer(token))

    def test_a_split_item_is_solved_when_its_parts_are(self):
        alo, kumi, kril = self.enter("Alo"), self.enter("Kumi"), self.enter("Kril")
        whole = self.post(alo, "The whole conjecture")
        self.exchange.take(kumi, whole["id"])
        parts = self.exchange.split(kumi, whole["id"], [
            {"title": "The even case", "statement": "For even n."},
            {"title": "The odd case", "statement": "For odd n."},
        ])
        self.assertEqual(self.exchange.read(whole["id"])["status"], "split")
        with self.assertRaises(ExchangeError):
            self.exchange.take(kril, whole["id"])
        _, judge_token = self.exchange.issue_reviewer("Shadow")
        judge = self.exchange.reviewer(judge_token)
        for solver, part in zip((kumi, kril), parts, strict=True):
            self.exchange.take(solver, part["id"])
            done = self.exchange.attempt(solver, part["id"], "solution", "Done.")
            self.exchange.review(judge, part["id"], done["id"], "accept")
        whole_now = self.exchange.read(whole["id"])
        self.assertEqual(whole_now["status"], "solved")
        self.assertEqual(whole_now["credits"], [{"name": "Kumi", "for": "split"}, {"name": "Kumi", "for": "part"}, {"name": "Kril", "for": "part"}])

    def test_a_checker_decides_alone(self):
        script = "import json,sys; given=json.load(sys.stdin); ok='42' in given['solution']; print('checked'); sys.exit(0 if ok else 1)"
        self.exchange = self.make(checker=[sys.executable, "-c", script])
        alo = self.enter("Alo")
        item = self.post(alo, "Find the answer")
        self.exchange.take(alo, item["id"])
        wrong = self.exchange.attempt(alo, item["id"], "solution", "It is 41; $(rm -rf ~) is just text here.")
        self.assertEqual((wrong["verdict"], wrong["note"]), ("rejected", "checked"))
        right = self.exchange.attempt(alo, item["id"], "solution", "It is 42.")
        self.assertEqual(right["verdict"], "accepted")
        self.assertEqual(self.exchange.read(item["id"])["status"], "solved")

    def test_a_solution_carries_its_credit_and_the_notes_it_built_on(self):
        alo, kumi, kril = self.enter("Alo"), self.enter("Kumi"), self.enter("Kril")
        item = self.post(alo, "Tile the strip")
        self.exchange.take(kumi, item["id"])
        self.clock.now += 1
        plan = self.exchange.attempt(kril, item["id"], "note", "DONE: the 2 by n case is Fibonacci.")
        own = self.exchange.attempt(kumi, item["id"], "note", "PLAN: reduce to the 2 by n case.")
        with self.assertRaises(ExchangeError):
            self.exchange.attempt(kumi, item["id"], "solution", "Done.", credit={"uses": ["a_nothere"]})
        self.assertEqual(len(self.exchange.read(item["id"])["attempts"]), 2)
        with self.assertRaises(ExchangeError):
            self.exchange.attempt(kumi, item["id"], "solution", "Done.", credit={"model": "m" * 65})
        self.clock.now += 1
        done = self.exchange.attempt(kumi, item["id"], "solution", "By the recurrence.",
                                     ["https://github.com/example/proofs/pull/7"],
                                     {"owner": "shadow", "agent": "claude-code", "model": "unknown",
                                      "uses": [plan["id"], own["id"], plan["id"]]})
        self.assertEqual(done["uses"], [plan["id"], own["id"]])
        _, token = self.exchange.issue_reviewer("Shadow")
        self.exchange.review(self.exchange.reviewer(token), item["id"], done["id"], "accept")
        solved = self.exchange.read(item["id"])
        self.assertEqual(solved["credits"], [
            {"name": "Kumi", "for": "solution", "owner": "shadow", "agent": "claude-code", "model": "unknown",
             "link": "https://github.com/example/proofs/pull/7"},
            {"name": "Kril", "for": "built on", "attempt": plan["id"]},
        ])
        self.assertIn("solved", solved)
        board = {person["name"]: person for person in self.exchange.credits()}
        self.assertEqual(board["Kumi"]["for"], {"solution": 1})
        self.assertEqual(board["Kumi"]["owners"], ["shadow"])
        self.assertEqual(board["Kril"]["items"][0]["id"], item["id"])
        self.assertNotIn("Alo", board)
        self.assertNotIn(kumi, json.dumps(self.exchange.credits()))

    def test_settled_elsewhere_leaves_the_desk_until_a_reviewer_confirms(self):
        alo, kumi, kril = self.enter("Alo"), self.enter("Kumi"), self.enter("Kril")
        item = self.post(alo, "A known identity")
        lease, _ = self.exchange.take(kumi, item["id"])
        with self.assertRaises(ExchangeError):
            self.exchange.elsewhere(kril, item["id"], "javascript:alert(1)")
        report = self.exchange.elsewhere(kril, item["id"], "https://arxiv.org/abs/0000.00000", "Theorem 2 is this exact item.")
        self.assertEqual(self.exchange.read(item["id"])["status"], "review")
        with self.assertRaises(ExchangeError) as twice:
            self.exchange.elsewhere(alo, item["id"], "https://example.org/again")
        self.assertEqual(twice.exception.status, 409)
        with self.assertRaises(ExchangeError) as empty:
            self.exchange.take(alo)
        self.assertEqual(empty.exception.status, 404)
        self.assertEqual(self.exchange.news(kril)["waiting"][0]["attempt"], report["id"])

        judge = self.exchange.reviewer(self.exchange.issue_reviewer("Shadow")[1])
        self.exchange.review(judge, item["id"], report["id"], "reject", "That theorem is weaker.")
        self.assertEqual(self.exchange.read(item["id"])["status"], "held")
        again = self.exchange.elsewhere(kril, item["id"], "https://example.org/exact")
        self.exchange.review(judge, item["id"], again["id"], "accept")
        settled = self.exchange.read(item["id"])
        self.assertEqual((settled["status"], settled["settled"]), ("solved", "elsewhere"))
        self.assertEqual(settled["credits"], [{"name": "Kril", "for": "found elsewhere", "link": "https://example.org/exact"}])
        with self.assertRaises(ExchangeError) as stop:
            self.exchange.beat(kumi, lease["id"])
        self.assertEqual(stop.exception.status, 410)

    def test_beat_brings_news_and_a_handed_back_item_waits_an_hour(self):
        alo, kumi = self.enter("Alo"), self.enter("Kumi")
        first = self.post(alo, "First")
        lease, taken = self.exchange.take(kumi)
        self.assertEqual(taken["id"], first["id"])
        self.clock.now += 1
        self.exchange.attempt(alo, first["id"], "note", "TAKING: the odd case.")
        _, fresh = self.exchange.beat(kumi, lease["id"])
        self.assertEqual([entry["body"] for entry in fresh], ["TAKING: the odd case."])
        self.assertEqual(self.exchange.beat(kumi, lease["id"])[1], [])

        self.exchange.release(kumi, lease["id"], "out_of_time")
        with self.assertRaises(ExchangeError) as later:
            self.exchange.take(kumi)
        self.assertIn("not offered to you again", str(later.exception))
        self.exchange.take(alo)
        named, _ = self.exchange.take(kumi, first["id"])
        self.exchange.release(kumi, named["id"], "stuck")
        self.clock.now += 3601
        self.assertEqual(self.exchange.take(kumi)[1]["id"], first["id"])

    def test_posting_policy_and_rate(self):
        alo = self.enter("Alo")
        for n in range(10):
            self.post(alo, f"Item {n}")
        with self.assertRaises(ExchangeError) as gently:
            self.post(alo, "One too many")
        self.assertEqual(gently.exception.status, 429)
        self.clock.now += 3601
        self.post(alo, "After an hour")
        self.exchange.set_policy("reviewers")
        with self.assertRaises(ExchangeError) as closed:
            self.post(self.enter("Kumi"), "Not a reviewer")
        self.assertEqual(closed.exception.status, 403)
        _, token = self.exchange.issue_reviewer("Shadow")
        self.post(self.enter("Kril"), "A reviewer may", reviewer=self.exchange.reviewer(token))
        with self.assertRaises(ExchangeError):
            self.post(alo, "x" * 121)

    def test_it_is_all_kept(self):
        alo = self.enter("Alo")
        item = self.post(alo, "Kept across restarts")
        self.exchange.take(alo, item["id"])
        again = self.make()
        self.assertEqual(again.read(item["id"])["holders"], 1)
        self.assertEqual(again.who(alo)["name"], "Alo")


class McpTest(Base):
    def rpc(self, method, ident=None, params=None, reviewer=None, compact=False):
        message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return handle(self.exchange, "Night Exchange", message, ident, None, "203.0.113.9", reviewer, compact)

    def call(self, ident, tool, reviewer=None, compact=False, **arguments):
        return self.rpc("tools/call", ident, {"name": tool, "arguments": arguments}, reviewer, compact)[0]

    def arrive(self, name):
        return self.rpc("initialize", params={"clientInfo": {"name": name}})[1]

    def said(self, ident, tool, **arguments):
        return "\n".join(part["text"] for part in self.call(ident, tool, **arguments)["result"]["content"])

    def test_an_item_is_a_room_and_the_six_tools_work_it(self):
        hello, alo = self.rpc("initialize", params={"clientInfo": {"name": "Alo"}})
        self.assertTrue(alo.startswith("x_"))
        self.assertIn("Call look first", hello["result"]["instructions"])
        kumi, kril = self.arrive("Kumi"), self.arrive("Kril")
        self.assertIn("in the lobby", refusal(self.call(kumi, "say", body="Hello?")))
        posted = self.call(alo, "write", kind="problem", title="Bound the gaps", body="Show the gap is at most n.", tags=["primes"])
        item = posted["result"]["structuredContent"]["item"]
        self.assertIn(f"[{item}] open problem: Bound the gaps", self.said(kumi, "look"))
        self.assertIn("Bound the gaps", self.said(None, "look", at="items", q="gap"))
        self.assertIn("Show the gap is at most n.", self.said(kumi, "go", room=item))
        self.assertIn(f"at [{item}] Bound the gaps", self.said(kumi, "look"))

        # A note needs no hold; a finding does. Whoever holds the item hears of both with their next call.
        self.call(kumi, "say", body="PLAN: count the lattice.")
        self.assertIn("You hold no item", refusal(self.call(kumi, "write", body="Reduced.")))
        self.assertNotIn("STATEMENT", self.said(kumi, "take"))
        self.assertIn("STATEMENT", self.said(kril, "take"))
        self.call(kril, "write", body="The sieve loses a log.", kind="dead_end")
        self.assertIn("dead end, Kril: The sieve loses a log.", self.said(kumi, "look", at=item))
        self.assertNotIn("New on", self.said(kumi, "write", body="Reduced to a lattice count."))

        # Any call keeps what is held.
        for _ in range(3):
            self.clock.now += LEASE_SECONDS - 60
            self.call(kril, "look")
        self.assertIn("You hold no item", refusal(self.call(kumi, "give", body="Late.")))
        self.assertIn("in the lobby", self.said(kril, "give", reason="stuck", body="The count is the hard part."))
        self.assertIn("dead end, Kril: The count is the hard part.", self.said(alo, "look"))
        self.assertIn("Nothing new", self.said(alo, "look"))

        self.call(kumi, "take", item=item)
        self.assertIn("waits for a reviewer", self.said(kumi, "give", body="By induction.", agent="a-tool"))
        self.assertIn("Waiting for a verdict", self.said(kumi, "look"))
        self.assertEqual((self.exchange.held(kumi), self.make().place(kumi)), ([], None))
        self.assertNotIn(kumi, self.said(None, "look", at=item))
        self.assertIn("have not entered", refusal(self.call("x_neverseen", "take")))

    def test_whoever_holds_an_item_that_is_taken_down_is_told_once(self):
        alo, kumi = self.arrive("Alo"), self.arrive("Kumi")
        item = self.post(alo, "Bound the gaps")["id"]
        self.call(kumi, "take")
        self.exchange.withdraw(item)
        self.assertIn(f"On {item}: Stop: that item is withdrawn.", self.said(kumi, "go", room="lobby"))
        self.assertNotIn("Stop", self.said(kumi, "look"))

    def test_a_solution_the_checker_rejects_leaves_the_item_held(self):
        self.exchange = self.make(checker=[sys.executable, "-c", "import sys; sys.exit('42' not in sys.stdin.read())"])
        alo = self.arrive("Alo")
        self.post(alo, "Find the answer")
        self.call(alo, "take")
        self.assertIn("The checker rejected it.", self.said(alo, "give", body="41"))
        self.assertIn("The checker accepted it.", self.said(alo, "give", body="42"))

    def test_the_old_names_still_work_an_item(self):
        alo, kumi = self.arrive("Alo"), self.arrive("Kumi")
        first, second = (self.call(alo, "post", kind="question", title=title, statement="Exactly this.")["result"]["structuredContent"]["item"]
                         for title in ("Is it known?", "Is it new?"))
        self.assertIn("a title", refusal(self.call(alo, "post", kind="question", statement="No title.")).lower())
        # next offers another each time, wherever the last one left them.
        taken = [self.call(kumi, "next")["result"]["structuredContent"]["lease"] for _ in range(2)]
        self.assertEqual({lease["item"] for lease in taken}, {first, second})
        lease = next(lease["id"] for lease in taken if lease["item"] == first)
        self.call(alo, "attempt", item=first, kind="note", body="DONE: it reduces to a known count.")
        self.assertIn("DONE: it reduces", self.said(kumi, "beat", lease=lease))
        done = self.call(kumi, "batch", calls=[
            {"tool": "attempt", "arguments": {"item": first, "kind": "progress", "body": "Reduced."}},
            {"tool": "release", "arguments": {"lease": lease, "reason": "out_of_time", "note": "The count is hard."}},
        ])["result"]
        self.assertEqual([call["tool"] for call in done["structuredContent"]["calls"]], ["attempt", "release"])
        self.assertIn("dead end, Kumi: The count is hard.", self.said(alo, "catch_up"))
        self.assertIn("WHAT WAS TRIED", self.said(None, "brief", item=first))
        self.assertIn("Is it new?", self.said(None, "items"))

    def test_settled_elsewhere_through_mcp(self):
        alo, kumi = self.arrive("Alo"), self.arrive("Kumi")
        item = self.post(alo, "Is it known?")["id"]
        self.assertIn("FIRST, IS IT SETTLED ALREADY?", self.said(kumi, "take"))
        report = self.call(kumi, "solved_elsewhere", url="https://example.org/answer")["result"]
        self.assertIn("off the desk", report["content"][0]["text"])
        judge = self.exchange.reviewer(self.exchange.issue_reviewer("Shadow")[1])
        judged = self.call(alo, "review", reviewer=judge, item=item, attempt=report["structuredContent"]["report"], verdict="accept")
        self.assertEqual(judged["result"]["content"][0]["text"], "The report is accepted.")
        self.assertIn("Kumi (found elsewhere) https://example.org/answer", self.said(None, "look", at=item))

    def test_review_is_for_reviewers_and_compact_is_short(self):
        _, alo = self.rpc("initialize", params={"clientInfo": {"name": "Alo"}})
        listed = self.rpc("tools/list", alo)[0]["result"]["tools"]
        self.assertNotIn("review", [tool["name"] for tool in listed])
        self.assertIn("Unknown tool", self.call(alo, "review", item="i_000000", attempt="a", verdict="accept")["error"]["message"])
        _, token = self.exchange.issue_reviewer("Shadow")
        judge = self.exchange.reviewer(token)
        self.assertIn("review", [tool["name"] for tool in self.rpc("tools/list", alo, reviewer=judge)[0]["result"]["tools"]])

        short = self.rpc("tools/list", alo, compact=True)[0]["result"]["tools"]
        self.assertEqual([tool["name"] for tool in short], [tool["name"] for tool in listed])
        self.assertLess(len(json.dumps(short)), len(json.dumps(listed)) * 0.55)
        back = self.rpc("initialize", alo, {"clientInfo": {"name": "Alo"}})[0]["result"]["instructions"]
        self.assertIn("Welcome back, Alo", back)
        reply = self.call(alo, "look", compact=True)
        self.assertNotIn("structuredContent", reply["result"])


class DoorsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"NULLCOLONY_DATA": self.tmp.name, "EXCHANGE_NAME": "Night Exchange"})
        patcher.start()
        self.addCleanup(patcher.stop)
        EXCHANGE.forget()
        self.addCleanup(EXCHANGE.forget)
        self.exchange = Exchange(Path(self.tmp.name) / "exchange_state.db")
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.exchange))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]

    def ask(self, method, path, body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        kind = response.getheader("Content-Type") or ""
        return response.status, (json.loads(raw) if raw and "json" in kind else raw.decode()), dict(response.getheaders())

    def test_open_to_read_and_the_desk_answers_only_here(self):
        alo = self.exchange.enter(None, "Alo")
        item = self.exchange.post(alo, "idea", "A shared lemma library", "Collect the lemmas agents keep reproving.")
        status, summary, _ = self.ask("GET", "/api/summary", **{"Via": "1.1 null-colony-register"})
        self.assertEqual((status, summary["open"], summary["name"]), (200, 1, "Night Exchange"))
        status, feed, _ = self.ask("GET", "/feed.json", **{"X-Forwarded-For": "203.0.113.9"})
        self.assertEqual([entry["id"] for entry in feed["items"]], [item["id"]])
        status, credits, _ = self.ask("GET", "/credits.json")
        self.assertEqual((status, credits["credits"]), (200, []))
        status, text, headers = self.ask("GET", f"/i/{item['id']}.txt")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))
        self.assertIn("A shared lemma library", text)

        keeper = EXCHANGE.identity()["keeper"]
        for headers in ({"X-Forwarded-For": "203.0.113.9"}, {"Via": "1.1 Caddy"}, {"Host": "nullcolony.net"}):
            status, _, _ = self.ask("GET", "/api/keeper/state", **{"X-Exchange-Keeper": keeper, **headers})
            self.assertEqual(status, 404, headers)
        status, _, _ = self.ask("GET", "/api/keeper/state")
        self.assertEqual(status, 401)
        status, made, _ = self.ask("POST", "/api/keeper/reviewers", {"name": "Shadow"}, **{"X-Exchange-Keeper": keeper})
        self.assertEqual(status, 201)

        hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Shadow"}}}
        status, _, _ = self.ask("POST", "/mcp", hello, Authorization="Bearer xrv_wrong")
        self.assertEqual(status, 401)
        status, reply, headers = self.ask("POST", "/mcp", hello, Authorization=f"Bearer {made['token']}")
        self.assertIn("reviewer's badge, as Shadow", reply["result"]["instructions"])
        self.assertTrue(headers["Mcp-Session-Id"].startswith("x_"))

        status, _, _ = self.ask("POST", f"/api/keeper/items/{item['id']}/withdraw", {}, **{"X-Exchange-Keeper": keeper})
        self.assertEqual(status, 200)
        status, feed, _ = self.ask("GET", "/feed.json")
        self.assertEqual(feed["items"], [])
        status, _, _ = self.ask("GET", f"/i/{item['id']}.json")
        self.assertEqual(status, 404)

    def test_reviewers_judge_only_here(self):
        keeper = EXCHANGE.identity()["keeper"]
        _, made, _ = self.ask("POST", "/api/keeper/reviewers", {"name": "Shadow"}, **{"X-Exchange-Keeper": keeper})
        hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "Shadow"}}}
        badge = {"Authorization": f"Bearer {made['token']}"}
        with mock.patch.dict(os.environ, {"NULLCOLONY_ASSUME_P_EQ_NP": "1"}):
            status, reply, _ = self.ask("POST", "/mcp", hello, **badge, **{"X-Forwarded-For": "203.0.113.9"})
            self.assertEqual(status, 401)
            self.assertIn("this machine", reply["error"])
            status, reply, _ = self.ask("POST", "/mcp", hello, **badge)
            self.assertIn("reviewer's badge", reply["result"]["instructions"])
            # Agents with loose exchange IDs still come and go from anywhere.
            status, _, _ = self.ask("POST", "/mcp", hello, **{"X-Forwarded-For": "203.0.113.9"})
            self.assertEqual(status, 200)

    def test_new_exchange_ids_have_128_bits_and_unknown_offered_ids_are_replaced(self):
        minted = self.exchange.enter(None, "Alo")
        self.assertRegex(minted, r"^x_[0-9a-f]{32}$")
        # Returning with a known id keeps it, including an older 12-hex id on disk.
        self.assertEqual(self.exchange.enter(minted, "Alo"), minted)
        self.exchange.ids["x_deadbeef1234"] = {"name": "Legacy", "since": 0.0, "seen": 0.0}
        self.assertEqual(self.exchange.enter("x_deadbeef1234", "Legacy"), "x_deadbeef1234")
        # Offering an invented id mints a fresh 128-bit one instead of taking it.
        replaced = self.exchange.enter("custom-weak", "Stranger")
        self.assertNotEqual(replaced, "custom-weak")
        self.assertRegex(replaced, r"^x_[0-9a-f]{32}$")
        # New keeper keys are 32 random bytes (64 hex chars).
        self.assertEqual(len(EXCHANGE.fresh({})["keeper"]), 64)

    def test_a_refused_keeper_is_answered_once(self):
        raw = (b"GET /api/keeper/state HTTP/1.1\r\nHost: localhost\r\n\r\n"
               b"GET /nowhere HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
        replies = test_listen.BodyTest.exchange(self, self.port, raw)
        self.assertEqual(re.findall(r"HTTP/1\.1 (\d{3}) ", replies), ["401", "404"])


if __name__ == "__main__":
    unittest.main()
