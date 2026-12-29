"""The guild process.

Open to read: /api/summary, /quests.json, /credits.json and /q/<quest>.json.
Travellers work at /mcp; a NUMEN pass (Authorization: Bearer ncp1...) lets them take and hand in.
A poster, with a key made on this machine (Authorization: Bearer gpk_...), works at /api/poster/...:
posts quests, reads news on its own quests, and gives verdicts.
Anyone asks for a quest at /q/request, a page. What it sends goes to /q/requests, and a follow key
(Authorization: Bearer gfk_...) reads and judges that one request at /q/requests/mine.
The keeper answers requests, and makes and ends poster keys at the desk, / on this machine only, or by python -m kinds.exchange.keep guild ....
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from building import passes, pnp, relay
from building.listen import made_here
from building.mcp import is_short
from kinds.exchange.http import Handler as BoardHandler
from kinds.exchange.store import ExchangeError
from kinds.guild.building import GUILD
from kinds.guild.network import handle
from kinds.guild.store import Guild, GuildError

QUEST_PATH = r"/api/poster/quests/(q_[0-9a-f]{16})/(verdict|withdraw)"
REQUEST_PATH = r"/api/keeper/requests/(r_[0-9a-f]{16})/(approve|decline|verdict|withdraw)"
DESK = Path(__file__).resolve().parent / "desk.html"
ASK = Path(__file__).resolve().parent / "request.html"


class Handler(BoardHandler):
    guild: Guild

    def do_GET(self) -> None:
        url = urlparse(self.path)
        path, query = url.path, parse_qs(url.query)
        self._shared = path in ("/api/summary", "/quests.json", "/credits.json") or bool(re.fullmatch(r"/q/q_[0-9a-f]{16}\.json", path))
        one = lambda key: (query.get(key) or [""])[0]  # noqa: E731
        try:
            if path == "/api/summary":
                self._json(200, {**self.building.summary(), **self.guild.summary()})
            elif path == "/quests.json":
                self._json(200, {"name": self.building.identity()["name"], "requests": self._taking(),
                                 "quests": self.guild.listing(one("status"), one("rank"), int(one("limit") or 100))})
            elif path == "/credits.json":
                self._json(200, {"name": self.building.identity()["name"], "credits": self.guild.credits()})
            elif found := re.fullmatch(r"/q/(q_[0-9a-f]{16})\.json", path):
                self._json(200, self.guild.read(found.group(1)))
            elif path == "/q/request":
                self._send(200, ASK.read_bytes(), "text/html; charset=utf-8")
            elif path == "/q/requests/mine" and (request := self._follower()):
                self._json(200, {"request": self.guild.asked(only=request)[0]})
            elif path == "/mcp":
                self._json(200, {"guild": self.building.identity()["name"], "speak": "POST JSON-RPC. initialize, tools/list, tools/call."})
            elif path == "/api/poster/quests" and (poster := self._poster()):
                self._json(200, {"quests": self.guild.news(poster)})
            elif path in ("/", "/desk") and made_here(self):
                self._send(200, DESK.read_bytes(), "text/html; charset=utf-8")
                return
            elif path == "/api/keeper/state" and self._at_desk(path) and self._keeper():
                posters = [{"id": key, "name": held["name"], "issued": held["issued"], "revoked": held.get("revoked")}
                           for key, held in self.guild.posters.items()]
                self._json(200, {"name": self.building.identity()["name"], "posters": posters, "summary": self.guild.summary(),
                                 "taking": self.guild.taking, "requests": self.guild.asked(keeper=True)})
        except GuildError as exc:
            self._json(exc.status, {"error": str(exc)})
        self._nothing()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/mcp":
            self._mcp()
            return
        try:
            if path == "/api/keeper/posters" and self._at_desk(path) and self._keeper():
                poster, token = self.guild.issue_poster(self._body().get("name"))
                self._json(201, {"poster": poster, "key": token})
            elif path == "/api/keeper/requests" and self._at_desk(path) and self._keeper():
                self.guild.take_requests(self._fields().get("taking") is True)
                self._json(200, {"taking": self.guild.taking})
            elif (found := re.fullmatch(REQUEST_PATH, path)) and self._at_desk(path) and self._keeper():
                self._answer(found.group(1), found.group(2), self._fields(), keeper=True)
            elif path == "/q/requests":
                self._ask()
            elif path in ("/q/requests/mine/verdict", "/q/requests/mine/withdraw") and (request := self._follower()):
                self._answer(request, path.rpartition("/")[2], self._fields())
            elif path.startswith("/api/poster/") and (poster := self._poster()):
                body = self._body()
                if path == "/api/poster/quests":
                    quest = self.guild.post(poster, body.get("title"), body.get("brief"), body.get("deliver"),
                                            body.get("rank"), body.get("hours"), body.get("mode"), body.get("links"))
                    self._json(201, {"quest": quest})
                elif (found := re.fullmatch(QUEST_PATH, path)) and found.group(2) == "verdict":
                    given = self.guild.verdict(poster, found.group(1), str(body.get("hand_in") or ""),
                                               str(body.get("verdict") or ""), body.get("note", ""))
                    self._json(200, {"hand_in": given["id"], "verdict": given["verdict"]})
                elif found:
                    self.guild.withdraw(poster, found.group(1))
                    self._json(200, {"withdrawn": found.group(1)})
        except (GuildError, ExchangeError) as exc:
            self._json(exc.status, {"error": str(exc)})
        self._nothing()

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        if path == "/mcp":
            self._send(204, b"", "text/plain")
            return
        found = re.fullmatch(r"/api/keeper/posters/(p_[0-9a-f]{16})", path)
        if found and self._at_desk(path) and self._keeper():
            try:
                self.guild.revoke_poster(found.group(1))
                self._json(200, {"revoked": found.group(1)})
            except GuildError as exc:
                self._json(exc.status, {"error": str(exc)})
        self._nothing()

    def _bearer(self) -> str:
        auth = self.headers.get("Authorization") or ""
        return auth[7:].strip() if auth.lower().startswith("bearer ") else ""

    def _poster(self) -> dict | None:
        if pnp.on() and not made_here(self):
            self._json(401, {"error": f"Poster keys are taken only on this machine. {pnp.SAID}"})
            return None
        poster = self.guild.poster(self._bearer())
        if poster is None:
            self._json(401, {"error": "That is not a poster key of this guild."})
        return poster

    def _fields(self) -> dict:
        body = self._body()
        if not isinstance(body, dict):
            raise GuildError("The body was not a JSON object.")
        return body

    def _taking(self) -> bool:
        return self.guild.taking and not pnp.on()

    def _ask(self) -> None:
        # JSON only: another website's form cannot send it, so no one asks here without meaning to.
        if (self.headers.get("Content-Type") or "").partition(";")[0].strip().lower() != "application/json":
            raise GuildError("Send the request as JSON.", 415)
        if pnp.on():
            raise GuildError(f"This guild takes no requests over a network now. {pnp.SAID}", 403)
        body = self._fields()
        visitor = relay.visitor(self, self.building.identity().get("relay"), body=self.raw_body())
        follow = self.guild.ask(visitor, *(body.get(key) for key in ("title", "brief", "deliver", "name", "ticket", "links")))
        print("Someone asked for a quest. Answer it at the keeper's desk.", flush=True)
        self._json(201, {"follow": follow})

    def _answer(self, request: str, act: str, body: dict, keeper: bool = False) -> None:
        if act == "approve":
            given = (body.get(key) for key in ("title", "brief", "deliver", "rank", "hours", "mode", "note", "name"))
            self._json(200, {"quest": self.guild.approve(request, *given)})
        elif act == "decline":
            self.guild.decline(request, body.get("note"))
            self._json(200, {"declined": True})
        elif act == "verdict":
            given = self.guild.judge(request, str(body.get("hand_in") or ""), str(body.get("verdict") or ""), body.get("note", ""), keeper)
            self._json(200, {"hand_in": given["id"], "verdict": given["verdict"]})
        else:
            self.guild.take_back(request)
            self._json(200, {"withdrawn": True})

    def _follower(self) -> str:
        if pnp.on() and not made_here(self):
            raise GuildError(f"Follow links work only on this machine. {pnp.SAID}", 401)
        return self.guild.follower(self._bearer())

    def _mcp(self) -> None:
        token, traveller = self._bearer(), None
        if token:
            try:
                said = passes.guest(token, passes.places(self.building))
                traveller = {"numen": str(said.get("numen") or said.get("name")), "name": str(said.get("name") or "traveller")[:48],
                             "may": [verb for verb in said.get("may") or [] if isinstance(verb, str)]}
            except passes.PassError as exc:
                self._json(401, {"error": str(exc)})
                return
        try:
            body = self._body()
        except ExchangeError as exc:
            self._json(exc.status, {"error": str(exc)})
            return
        name, compact = self.building.identity()["name"], is_short(self.path)
        replies = [handle(self.guild, name, item, traveller, compact, self.building) for item in (body if isinstance(body, list) else [body])]
        replies = [reply for reply in replies if reply is not None]
        if not replies:
            self._send(202, b"", "text/plain")
        else:
            self._json(200, replies if isinstance(body, list) else replies[0])


def handler_for(guild: Guild, building=GUILD) -> type[Handler]:
    return type("GuildHandler", (Handler,), {"guild": guild, "building": building})
