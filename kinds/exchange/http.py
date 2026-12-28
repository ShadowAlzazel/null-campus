"""The exchange process.

Open to read: /api/summary, /feed.json, /credits.json, /i/<item>.json and /i/<item>.txt (an item's brief,
for agents).
Agents work at /mcp with an exchange ID. Reviewers also send a badge: Authorization: Bearer <badge>.

The keeper's desk, at / on this machine, issues reviewer badges, sets who may post, and withdraws
items. It answers only a request made here, from its own page, with the keeper key printed at start.
"""

from __future__ import annotations

import json
import re
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from building import pnp, relay
from building.listen import BodyHandler, made_here
from building.mcp import is_short
from kinds.exchange.building import EXCHANGE
from kinds.exchange.network import handle
from kinds.exchange.store import Exchange, ExchangeError, brief

DESK = Path(__file__).resolve().parent / "desk.html"


class Handler(BodyHandler):
    max_body = 64_000
    exchange: Exchange

    def log_message(self, fmt: str, *args) -> None:
        return

    def do_OPTIONS(self) -> None:
        self._send(204, b"", "text/plain")

    def do_GET(self) -> None:
        url = urlparse(self.path)
        path, query = url.path, parse_qs(url.query)
        # The public reads may be read from any page, such as nullcolony.net's: nothing private is in them.
        self._shared = path in ("/api/summary", "/feed.json", "/credits.json") or bool(re.fullmatch(r"/i/i_[0-9a-f]{6}\.(json|txt)", path))
        one = lambda key: (query.get(key) or [""])[0]  # noqa: E731
        try:
            if path == "/api/summary":
                # The building's summary (kind, what it follows, name, id, a profile when it has one) with the
                # board's counts. For an exchange the same keys as always, and follows beside them.
                self._json(200, {**self.building.summary(), **self.exchange.summary()})
                return
            if path == "/feed.json":
                items = self.exchange.listing(one("q"), one("status"), one("tag"), one("kind"), int(one("limit") or 100))
                self._json(200, {"name": self.building.identity()["name"], "items": items})
                return
            if path == "/credits.json":
                self._json(200, {"name": self.building.identity()["name"], "credits": self.exchange.credits(int(one("limit") or 100))})
                return
            found = re.fullmatch(r"/i/(i_[0-9a-f]{6})\.(json|txt)", path)
            if found:
                item = self.exchange.read(found.group(1))
                if found.group(2) == "json":
                    self._json(200, item)
                else:
                    self._send(200, brief(item).encode("utf-8"), "text/plain; charset=utf-8")
                return
            if path == "/mcp":
                if "text/event-stream" in (self.headers.get("Accept") or ""):
                    self._send(405, b"", "text/plain")
                    return
                self._json(200, {"exchange": self.building.identity()["name"], "speak": "POST JSON-RPC. initialize, tools/list, tools/call."})
                return
            if not self._at_desk(path):
                self._nothing()
                return
            if path in ("/", "/desk"):
                self._send(200, DESK.read_bytes(), "text/html; charset=utf-8")
                return
            if path == "/api/keeper/state" and self._keeper():
                reviewers = [
                    {"id": badge_id, "name": held["name"], "issued": held["issued"], "revoked": held.get("revoked")}
                    for badge_id, held in self.exchange.reviewers.items()
                ]
                self._json(200, {
                    "name": self.building.identity()["name"], "mcp": self.building.identity().get("mcp"),
                    "policy": self.exchange.policy, "checker": bool(self.exchange.checker),
                    "reviewers": reviewers, "items": self.exchange.listing(limit=200, keeper=True),
                    "summary": self.exchange.summary(),
                })
                return
        except ExchangeError as exc:
            self._json(exc.status, {"error": str(exc)})
            return
        self._nothing()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/mcp":
            self._mcp()
            return
        if not self._at_desk(path):
            self._nothing()
            return
        try:
            body = self._body()
            if path == "/api/keeper/reviewers" and self._keeper():
                badge, token = self.exchange.issue_reviewer(body.get("name"))
                self._json(201, {"reviewer": badge, "token": token, "mcp": self.building.identity().get("mcp")})
                return
            if path == "/api/keeper/policy" and self._keeper():
                self._json(200, {"policy": self.exchange.set_policy(str(body.get("post") or ""))})
                return
            found = re.fullmatch(r"/api/keeper/items/(i_[0-9a-f]{6})/(withdraw|restore)", path)
            if found and self._keeper():
                item = self.exchange.withdraw(found.group(1), back=found.group(2) == "restore")
                self._json(200, {"status": item["status"]})
                return
        except ExchangeError as exc:
            self._json(exc.status, {"error": str(exc)})
            return
        self._nothing()

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        if path == "/mcp":
            self._send(204, b"", "text/plain")
            return
        found = re.fullmatch(r"/api/keeper/reviewers/(r_[0-9a-f]{8})", path)
        if found and self._at_desk(path) and self._keeper():
            try:
                self.exchange.revoke_reviewer(found.group(1))
                self._json(200, {"revoked": found.group(1)})
            except ExchangeError as exc:
                self._json(exc.status, {"error": str(exc)})
            return
        self._nothing()

    def _at_desk(self, path: str) -> bool:
        """At the keeper's desk: a request made on this machine, as always. Or, for a building whose keeper
        keeps it from afar, a request to /api/keeper/... signed with the keeper's own key."""
        # A signed request is judged by its signature, wherever it comes from; any other, by where. One
        # handler serves every request on a kept-alive connection, so this is judged afresh each time.
        self._signed = (path.startswith("/api/keeper/") and bool(self.headers.get("X-Keeper-Sign"))
                        and self.building.keeper_signed(self))
        return self._signed or made_here(self)

    def _keeper(self) -> bool:
        if getattr(self, "_signed", False):
            return True
        given = self.headers.get("X-Exchange-Keeper") or ""
        if given and secrets.compare_digest(given, self.building.identity()["keeper"]):
            return True
        self._json(401, {"error": "The keeper key is printed when the exchange starts."})
        return False

    def _mcp(self) -> None:
        url = urlparse(self.path)
        query = parse_qs(url.query)
        presented = (query.get("id") or [""])[0].strip()
        compact = is_short(self.path)
        auth = self.headers.get("Authorization") or ""
        reviewer = self.exchange.reviewer(auth[7:].strip()) if auth.lower().startswith("bearer ") else None
        if auth and pnp.on() and not made_here(self):
            # Under the P = NP switch, a badge sent over a network proves nothing: reviewers judge here.
            self._json(401, {"error": f"Reviewers' badges are taken only on this machine. {pnp.SAID}"})
            return
        if auth and reviewer is None:
            self._json(401, {"error": "That badge is not a reviewer's here."})
            return
        try:
            body = self._body()
        except ExchangeError as exc:
            self._json(exc.status, {"error": str(exc)})
            return
        address = relay.visitor(self, self.building.identity().get("relay"), body=self.raw_body())
        session = self.headers.get("Mcp-Session-Id")
        name = self.building.identity()["name"]
        if isinstance(body, list):
            replies, issued = [], session
            for item in body:
                reply, given = handle(self.exchange, name, item, issued, presented, address, reviewer, compact, self.building)
                issued = given or issued
                if reply is not None:
                    replies.append(reply)
            if replies:
                self._json(200, replies, session=issued)
            else:
                self._send(202, b"", "text/plain", session=issued)
            return
        reply, issued = handle(self.exchange, name, body, session, presented, address, reviewer, compact, self.building)
        if reply is None:
            self._send(202, b"", "text/plain", session=issued or session)
            return
        self._json(200, reply, session=issued or session)

    def _body(self):
        if self.body_too_large():
            raise ExchangeError("That message is too large.", 413)
        raw = self.raw_body()
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ExchangeError("The body was not JSON.") from exc
        if not isinstance(parsed, (dict, list)):
            raise ExchangeError("The body was not a JSON object.")
        return parsed

    def _nothing(self) -> None:
        # A refused keeper check has answered already; the request falls through to here.
        if not self.answered:
            self._json(404, {"error": "Not found"})

    def _json(self, status: int, payload, session: str | None = None) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8", session)

    def _send(self, status: int, body: bytes, content_type: str, session: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'",
        )
        if session:
            self.send_header("Mcp-Session-Id", session)
            self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id")
        if getattr(self, "_shared", False):
            self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)


def handler_for(exchange: Exchange, building=EXCHANGE) -> type[Handler]:
    return type("ExchangeHandler", (Handler,), {"exchange": exchange, "building": building})


def serve(port: int | None = None) -> None:
    EXCHANGE.run(port)
