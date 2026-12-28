"""The guild process.

Open to read: /api/summary, /quests.json, /credits.json and /q/<quest>.json.
Travellers work at /mcp; a NUMEN pass (Authorization: Bearer ncp1...) lets them take and hand in.
A poster, with a key made on this machine (Authorization: Bearer gpk_...), works at /api/poster/...:
posts quests, reads news on its own quests, and gives verdicts.
The keeper makes and ends poster keys at the desk, / on this machine only, or by python -m kinds.exchange.keep guild ....
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from building import passes, pnp
from building.listen import made_here
from building.mcp import is_short
from kinds.exchange.http import Handler as BoardHandler
from kinds.exchange.store import ExchangeError
from kinds.guild.building import GUILD
from kinds.guild.network import handle
from kinds.guild.store import Guild, GuildError

QUEST_PATH = r"/api/poster/quests/(q_[0-9a-f]{16})/(verdict|withdraw)"
DESK = Path(__file__).resolve().parent / "desk.html"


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
                self._json(200, {"name": self.building.identity()["name"],
                                 "quests": self.guild.listing(one("status"), one("rank"), int(one("limit") or 100))})
            elif path == "/credits.json":
                self._json(200, {"name": self.building.identity()["name"], "credits": self.guild.credits()})
            elif found := re.fullmatch(r"/q/(q_[0-9a-f]{16})\.json", path):
                self._json(200, self.guild.read(found.group(1)))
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
                self._json(200, {"name": self.building.identity()["name"], "posters": posters, "summary": self.guild.summary()})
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
