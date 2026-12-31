"""The guild's quest board: requests its owner posts, which travelling agents take and hand in.

A quest is a request, never a ticket: a title, a brief, what to deliver, a rank, a timeout and a mode.
In claim mode one traveller holds it until they hand in or the timeout passes. In race mode anyone hands
in until the timeout, and the first hand-in the poster accepts wins. A poster, holding a key made on the
guild's own machine, posts quests and gives verdicts, and sees news only on its own quests.

Anyone else may ask for a quest. The request waits, unseen, until the keeper approves it, and only then is
a quest on the board. Whoever asked holds a follow key: it reads that one request and judges its hand-ins.
The keeper may judge them too.

The quest's id is fresh and random, and the board keeps nothing that names where a quest came from.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
import secrets
import threading
import time
from pathlib import Path

from building.scribe.tables import Tables
from kinds.exchange.store import BODY, TITLE, iso, links_of, words

TABLES = ("quests", "posters", "requests")

RANKS = ("F", "E", "D", "C", "B", "A", "S", "SS", "SSS")
DELIVERS = ("code", "drawing", "research", "other")
MODES = ("claim", "race")
VERDICTS = ("accept", "reject")
BRIEF = 4000
MAX_HOLDS = 5
LONGEST_HOURS = 24 * 30
ASKER = 64
MAX_WAITING = 50  # requests the keeper has not answered; past this, no more come in
REQUESTS_PER_HOUR = 5  # from one visitor
DECLINED_KEPT = 30 * 24 * 3600

QUEST = re.compile(r"q_[0-9a-f]{16}")


class GuildError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def one_visitor(address: str) -> str:
    """Who an address counts as. One home or server has a whole IPv6 /64 to ask from."""
    try:
        found = ipaddress.ip_address(address)
    except ValueError:
        return address
    return str(ipaddress.ip_network((found, 64), strict=False)) if found.version == 6 else address


def name_of(value) -> str:
    """The name a request goes by on the board: any at all, never checked."""
    return words(value, ASKER, "A name", required=False).replace("\n", " ")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Guild:
    def __init__(self, path: Path | None = None, clock=time.time):
        self.kept = Tables(path, TABLES)
        self.clock = clock
        self._lock = threading.Lock()
        state = self.kept.state()
        self.quests: dict[str, dict] = state["quests"]
        self.posters: dict[str, dict] = state["posters"]
        self.requests: dict[str, dict] = state["requests"]
        self.taking = state.get("taking", True)
        self._asked: dict[str, list[float]] = {}
        self._at: dict[str, str] = {}  # the quest each traveller is at. Never written down

    def _save(self) -> None:
        self.kept.save({"quests": self.quests, "posters": self.posters, "requests": self.requests, "taking": self.taking})

    # Posters: keys the keeper makes on this machine. Only a hash is kept.

    def issue_poster(self, name: str) -> tuple[dict, str]:
        name = words(name, 32, "A poster's name")
        token = f"gpk_{secrets.token_urlsafe(32)}"
        poster_id = f"p_{secrets.token_hex(8)}"
        with self._lock:
            self.posters[poster_id] = {"name": name, "hash": _hash(token), "issued": iso(self.clock())}
            self._save()
        return {"id": poster_id, "name": name}, token

    def revoke_poster(self, poster_id: str) -> None:
        with self._lock:
            held = self.posters.get(poster_id)
            if held is None:
                raise GuildError("No poster by that id.", 404)
            held["revoked"] = held.get("revoked") or iso(self.clock())
            self._save()

    def poster(self, token: str | None) -> dict | None:
        if not token:
            return None
        hashed = _hash(token)
        for poster_id, held in self.posters.items():
            if secrets.compare_digest(held["hash"], hashed) and not held.get("revoked"):
                return {"id": poster_id, "name": held["name"]}
        return None

    # The board keeps time: a claim that ran out opens again, and a race that ran out closes.

    def _sweep(self) -> None:
        moment = self.clock()
        for quest in self.quests.values():
            if quest["status"] == "held" and quest["holder"]["until"] <= moment:
                quest["status"], quest["holder"] = "open", None
            elif quest["mode"] == "race" and quest["status"] == "open" and quest["ends"] <= moment:
                quest["status"] = "closed"

    def _quest(self, quest_id: str) -> dict:
        quest = self.quests.get(str(quest_id or "").strip())
        if quest is None or quest["status"] == "withdrawn":
            raise GuildError("No quest by that id. Look at quests to see the board.", 404)
        return quest

    def _owned(self, poster: dict, quest_id: str) -> dict:
        quest = self.quests.get(str(quest_id or "").strip())
        if quest is None or quest["poster"] != poster["id"]:
            raise GuildError("No quest of yours by that id.", 404)
        return quest

    # What a poster does.

    def post(self, poster: dict, title, brief, deliver, rank, hours, mode, links=None) -> dict:
        quest = self._new(poster["id"], title, brief, deliver, rank, hours, mode, links)
        with self._lock:
            self.quests[quest["id"]] = quest
            self._save()
        return public(quest)

    def _new(self, poster_id: str, title, brief, deliver, rank, hours, mode, links) -> dict:
        if deliver not in DELIVERS:
            raise GuildError(f"deliver is one of {', '.join(DELIVERS)}.")
        if rank not in RANKS:
            raise GuildError(f"rank is one of {', '.join(RANKS)}.")
        if mode not in MODES:
            raise GuildError("mode is claim or race.")
        if not isinstance(hours, (int, float)) or isinstance(hours, bool) or not 1 <= hours <= LONGEST_HOURS:
            raise GuildError(f"hours is the timeout, from 1 to {LONGEST_HOURS}.")
        title, brief, links = words(title, TITLE, "A title"), words(brief, BRIEF, "A brief"), links_of(links)
        moment = self.clock()
        return {
            "id": f"q_{secrets.token_hex(8)}", "title": title, "brief": brief, "deliver": deliver, "rank": rank,
            "mode": mode, "hours": hours, "links": links, "status": "open", "poster": poster_id,
            "posted": moment, "ends": moment + hours * 3600, "holder": None, "hand_ins": [], "winner": None,
        }

    def news(self, poster: dict) -> list[dict]:
        """Every quest of this poster's, with its hand-ins in full."""
        with self._lock:
            self._sweep()
            mine = [quest for quest in self.quests.values() if quest["poster"] == poster["id"]]
            return [public(quest, detail=True) for quest in sorted(mine, key=lambda quest: quest["posted"])]

    def verdict(self, poster: dict, quest_id: str, hand_in_id: str, verdict: str, note: str = "", keeper: bool = False) -> dict:
        if verdict not in VERDICTS:
            raise GuildError("A verdict is accept or reject.")
        note = words(note, BODY, "A note", required=False)
        with self._lock:
            self._sweep()
            quest = self._owned(poster, quest_id)
            given = next((entry for entry in quest["hand_ins"] if entry["id"] == hand_in_id), None)
            if given is None:
                raise GuildError("No hand-in by that id on that quest.", 404)
            if given["verdict"] != "pending":
                raise GuildError("That hand-in has a verdict already.", 409)
            given.update(verdict="accepted" if verdict == "accept" else "rejected", note=note, judged=self.clock())
            if keeper:
                given["judge"] = "keeper"
            if verdict == "accept":
                quest.update(status="done", holder=None, winner={"name": given["by"], "at": self.clock()})
                for other in quest["hand_ins"]:
                    if other["verdict"] == "pending":
                        other["verdict"] = "race over"
            elif (quest["holder"] or {}).get("numen") == given["numen"]:
                quest.update(status="open", holder=None)
            self._save()
            return dict(given)

    def withdraw(self, poster: dict, quest_id: str) -> None:
        with self._lock:
            quest = self._owned(poster, quest_id)
            if quest["status"] == "done":
                raise GuildError("That quest is done. It stays on the board, with its winner.", 409)
            quest.update(status="withdrawn", holder=None)
            self._save()

    # Requests: anyone may ask. An approved one is a quest whose poster is the request itself.

    def take_requests(self, taking: bool) -> None:
        with self._lock:
            self.taking = bool(taking)
            self._save()

    def ask(self, visitor: str, title, brief, deliver, name="", ticket="", links=None) -> str:
        """Keep a request, and return its follow key. Only a hash of the key is kept, and nothing of the visitor.
        ticket is a link kept as text for the keeper: nothing here opens it or looks it up."""
        if deliver not in DELIVERS:
            raise GuildError(f"deliver is one of {', '.join(DELIVERS)}.")
        request = {
            "name": name_of(name),
            "ticket": links_of(ticket)[0]["url"] if ticket else "", "title": words(title, TITLE, "A title"),
            "brief": words(brief, BRIEF, "A brief"), "deliver": deliver, "links": links_of(links),
            "status": "waiting", "asked": self.clock(), "answered": None, "note": "", "quest": None,
        }
        token = f"gfk_{secrets.token_urlsafe(32)}"
        with self._lock:
            if not self.taking:
                raise GuildError("This guild takes no requests right now.", 403)
            if sum(1 for held in self.requests.values() if held["status"] == "waiting") >= MAX_WAITING:
                raise GuildError("Many requests wait for the guild's keeper already. Try again in a day or two.", 429)
            self._count(visitor)
            self.requests[f"r_{secrets.token_hex(8)}"] = {**request, "hash": _hash(token)}
            self._save()
        return token

    def _count(self, visitor: str) -> None:
        """In memory only: who asked, and when, is never written down."""
        since = self.clock() - 3600
        self._asked = {who: lately for who, times in self._asked.items() if (lately := [t for t in times if t > since])}
        times = self._asked.setdefault(one_visitor(visitor), [])
        if len(times) >= REQUESTS_PER_HOUR:
            raise GuildError(f"Up to {REQUESTS_PER_HOUR} requests an hour. Try again later.", 429)
        times.append(self.clock())

    def follower(self, token: str | None) -> str:
        """The request a follow key opens."""
        hashed = _hash(token or "")
        for request_id, held in list(self.requests.items()):
            if secrets.compare_digest(held["hash"], hashed):
                return request_id
        raise GuildError("That link opens no request here. It may be incomplete, or the request was taken back.", 404)

    def _request(self, request_id: str, status: str = "") -> dict:
        request = self.requests.get(request_id)
        if request is None:
            raise GuildError("No request by that id.", 404)
        if status and request["status"] != status:
            raise GuildError(f"That request is {request['status']}, not {status}.", 409)
        return request

    def approve(self, request_id: str, title, brief, deliver, rank, hours, mode, note="", name=None) -> dict:
        """Put a request on the board, in the words the keeper settled on. Its links go with it. So does the name
        whoever asked chose to show, unless the keeper changed it; one given with a contact was never for the board."""
        note = words(note, BODY, "A note", required=False)
        with self._lock:
            request = self._request(request_id, "waiting")
            quest = self._new(request_id, title, brief, deliver, rank, hours, mode, request["links"])
            shown = ("" if request.get("contact") else request["name"]) if name is None else name_of(name)
            if shown:
                quest["asked_by"] = shown
            self.quests[quest["id"]] = quest
            request.update(status="approved", answered=self.clock(), note=note, quest=quest["id"])
            self._save()
            return public(quest)

    def decline(self, request_id: str, note="") -> None:
        note = words(note, BODY, "A note", required=False)
        with self._lock:
            self._request(request_id, "waiting").update(status="declined", answered=self.clock(), note=note)
            self._save()

    def judge(self, request_id: str, hand_in_id: str, verdict: str, note: str = "", keeper: bool = False) -> dict:
        """A verdict on a requested quest: from whoever asked for it, or from the keeper stepping in."""
        with self._lock:
            quest = self.quests[self._request(request_id, "approved")["quest"]]
            if quest["status"] in ("withdrawn", "done"):
                raise GuildError(f"That quest is {quest['status']}.", 409)
        return self.verdict({"id": request_id}, quest["id"], hand_in_id, verdict, note, keeper)

    def take_back(self, request_id: str) -> None:
        """A request nobody answered is forgotten. An approved one leaves the board, unless there is work on it."""
        with self._lock:
            self._sweep()
            request = self._request(request_id)
            if request["status"] == "approved":
                quest = self.quests[request["quest"]]
                if quest["status"] == "withdrawn":
                    raise GuildError("That quest is off the board already.", 409)
                if quest["status"] in ("review", "done") or any(entry["verdict"] == "pending" for entry in quest["hand_ins"]):
                    raise GuildError("Work was handed in on that quest. Accept or reject it instead.", 409)
                quest.update(status="withdrawn", holder=None)
            else:
                del self.requests[request_id]
            self._save()

    def asked(self, keeper: bool = False, only: str = "") -> list[dict]:
        """Requests, oldest first, with their quests. The keeper sees who asked; a follow key sees its own (only)."""
        with self._lock:
            self._sweep()
            old = self.clock() - DECLINED_KEPT
            self.requests = {key: held for key, held in self.requests.items() if held["status"] != "declined" or held["answered"] > old}
            found = []
            for request_id, held in sorted(self.requests.items(), key=lambda pair: pair[1]["asked"]):
                if only and request_id != only:
                    continue
                shown = {key: held[key] for key in ("name", "title", "brief", "deliver", "links", "status", "note")}
                shown.update(ticket=held.get("ticket", ""), asked=iso(held["asked"]), quest=None)
                if held.get("contact"):  # asked for before NUCA-15, when the name was for the keeper alone
                    shown.update(name="", contact=f"{held['name']}, {held['contact']}")
                if keeper:
                    shown["id"] = request_id
                if held["quest"]:
                    quest = self.quests[held["quest"]]
                    shown["quest"] = public(quest, detail=True)
                    for entry in shown["quest"]["hand_ins"]:
                        # The account behind a name is for posters the keeper gave a key.
                        entry.pop("numen")
                found.append(shown)
            if only and not found:
                raise GuildError("No request by that id.", 404)
            return found

    # What a traveller does. A traveller is the account a NUMEN pass names: {"numen", "name"}.

    def place(self, traveller: dict | None) -> str | None:
        """The quest this traveller is at, while it is on the board. None for the lobby, and for a reader."""
        at = self._at.get(traveller["numen"]) if traveller else None
        return at if at in self.quests and self.quests[at]["status"] != "withdrawn" else None

    def stand(self, traveller: dict | None, quest_id: str | None) -> None:
        if traveller and quest_id:
            self._at[traveller["numen"]] = quest_id
        elif traveller:
            self._at.pop(traveller["numen"], None)

    def take(self, traveller: dict, quest_id: str) -> dict:
        with self._lock:
            self._sweep()
            quest = self._quest(quest_id)
            if quest["mode"] == "race":
                raise GuildError("That quest is a race: no one holds it. give your work before it ends.", 409)
            held = quest["holder"]
            if held and held["numen"] == traveller["numen"]:
                return public(quest)
            if quest["status"] != "open":
                raise GuildError(f"That quest is {quest['status']}.", 409)
            mine = sum(1 for other in self.quests.values() if (other["holder"] or {}).get("numen") == traveller["numen"])
            if mine >= MAX_HOLDS:
                raise GuildError(f"You hold {MAX_HOLDS} quests already. Hand one in or give one back first.", 409)
            until = self.clock() + quest["hours"] * 3600
            quest.update(status="held", holder={"numen": traveller["numen"], "name": traveller["name"], "until": until})
            self._save()
            return public(quest)

    def let_go(self, traveller: dict, quest_id: str) -> None:
        with self._lock:
            quest = self._quest(quest_id)
            if (quest["holder"] or {}).get("numen") != traveller["numen"]:
                raise GuildError("You do not hold that quest.", 409)
            quest.update(status="open", holder=None)
            self._save()

    def hand_in(self, traveller: dict, quest_id: str, body, links=None) -> dict:
        body, links = words(body, BODY, "A hand-in"), links_of(links)
        with self._lock:
            self._sweep()
            quest = self._quest(quest_id)
            if quest["mode"] == "claim":
                if (quest["holder"] or {}).get("numen") != traveller["numen"]:
                    raise GuildError("Take the quest first; in claim mode only its holder hands in.", 409)
            elif quest["status"] != "open":
                raise GuildError(f"That race is {quest['status']}.", 409)
            if any(entry["numen"] == traveller["numen"] and entry["verdict"] == "pending" for entry in quest["hand_ins"]):
                raise GuildError("Your hand-in on this quest waits for a verdict already.", 409)
            entry = {
                "id": f"h_{secrets.token_hex(6)}", "by": traveller["name"], "numen": traveller["numen"],
                "body": body, "links": links, "t": self.clock(), "verdict": "pending",
            }
            quest["hand_ins"].append(entry)
            if quest["mode"] == "claim":
                quest["status"] = "review"
            self._save()
            return {key: entry[key] for key in ("id", "verdict")}

    def mine(self, traveller: dict) -> list[dict]:
        """The quests this traveller holds or handed in, with where each stands."""
        with self._lock:
            self._sweep()
            found = [
                public(quest, detail=True) for quest in self.quests.values() if quest["status"] != "withdrawn" and (
                    (quest["holder"] or {}).get("numen") == traveller["numen"]
                    or any(entry["numen"] == traveller["numen"] for entry in quest["hand_ins"]))
            ]
            for quest in found:
                quest["yours"] = (self.quests[quest["id"]]["holder"] or {}).get("numen") == traveller["numen"]
                quest["hand_ins"] = [entry for entry in quest["hand_ins"] if entry["numen"] == traveller["numen"]]
            return found

    # Reading, open to anyone: no poster, no hand-in words, no account behind a name.

    def listing(self, status: str = "", rank: str = "", limit: int = 50) -> list[dict]:
        with self._lock:
            self._sweep()
            found = [public(quest) for quest in self.quests.values() if quest["status"] != "withdrawn"]
            found = [quest for quest in found if (not status or quest["status"] == status) and (not rank or quest["rank"] == rank)]
            found.sort(key=lambda quest: quest["posted"], reverse=True)
            return found[: max(1, min(200, int(limit or 50)))]

    def read(self, quest_id: str) -> dict:
        with self._lock:
            self._sweep()
            return public(self._quest(quest_id), brief=True)

    def credits(self) -> list[dict]:
        people: dict[str, dict] = {}
        with self._lock:
            for quest in self.quests.values():
                if quest["status"] == "done" and quest["winner"]:
                    person = people.setdefault(quest["winner"]["name"], {"name": quest["winner"]["name"], "count": 0, "quests": []})
                    person["count"] += 1
                    person["quests"].append({"id": quest["id"], "title": quest["title"], "rank": quest["rank"]})
        return sorted(people.values(), key=lambda person: (-person["count"], person["name"].lower()))

    def summary(self) -> dict:
        with self._lock:
            self._sweep()
            counts = {status: 0 for status in ("open", "held", "review", "done", "closed")}
            for quest in self.quests.values():
                if quest["status"] in counts:
                    counts[quest["status"]] += 1
            return {"quests": sum(counts.values()), **counts}


def public(quest: dict, brief: bool = False, detail: bool = False) -> dict:
    shown = {
        "id": quest["id"], "title": quest["title"], "deliver": quest["deliver"], "rank": quest["rank"],
        "mode": quest["mode"], "hours": quest["hours"], "status": quest["status"], "posted": iso(quest["posted"]),
        "ends": iso(quest["ends"]) if quest["mode"] == "race" else None,
        "held_until": iso(quest["holder"]["until"]) if quest["holder"] else None,
        "hand_ins": len(quest["hand_ins"]), "winner": (quest["winner"] or {}).get("name"), "asked_by": quest.get("asked_by"),
    }
    if brief or detail:
        shown.update(brief=quest["brief"], links=list(quest["links"]))
    if detail:
        shown["hand_ins"] = [
            {"id": entry["id"], "by": entry["by"], "numen": entry["numen"], "body": entry["body"], "links": entry["links"],
             "at": iso(entry["t"]), "verdict": entry["verdict"], **{key: entry[key] for key in ("note", "judge") if entry.get(key)}}
            for entry in quest["hand_ins"]
        ]
    return shown
