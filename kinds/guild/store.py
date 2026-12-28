"""The guild's quest board: requests its owner posts, which travelling agents take and hand in.

A quest is a request, never a ticket: a title, a brief, what to deliver, a rank, a timeout and a mode.
In claim mode one traveller holds it until they hand in or the timeout passes. In race mode anyone hands
in until the timeout, and the first hand-in the poster accepts wins. Only a poster, holding a key made on
the guild's own machine, posts quests and gives verdicts, and a poster sees news only on its own quests.

The quest's id is fresh and random, and the board keeps nothing that names where a quest came from.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from pathlib import Path

from building import data
from kinds.exchange.store import BODY, TITLE, iso, links_of, words

RANKS = ("F", "E", "D", "C", "B", "A", "S", "SS", "SSS")
DELIVERS = ("code", "drawing", "research", "other")
MODES = ("claim", "race")
VERDICTS = ("accept", "reject")
BRIEF = 4000
MAX_HOLDS = 5
LONGEST_HOURS = 24 * 30

QUEST = re.compile(r"q_[0-9a-f]{16}")


class GuildError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Guild:
    def __init__(self, path: Path | None = None, clock=time.time):
        self.path = path
        self.clock = clock
        self._lock = threading.Lock()
        self.quests: dict[str, dict] = {}
        self.posters: dict[str, dict] = {}
        if path and path.exists():
            kept = json.loads(path.read_text(encoding="utf-8"))
            self.quests = kept.get("quests", {})
            self.posters = kept.get("posters", {})

    def _save(self) -> None:
        if self.path:
            data.write_json(self.path, {"quests": self.quests, "posters": self.posters})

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
            raise GuildError("No quest by that id. Call quests to look.", 404)
        return quest

    def _owned(self, poster: dict, quest_id: str) -> dict:
        quest = self.quests.get(str(quest_id or "").strip())
        if quest is None or quest["poster"] != poster["id"]:
            raise GuildError("No quest of yours by that id.", 404)
        return quest

    # What a poster does.

    def post(self, poster: dict, title, brief, deliver, rank, hours, mode, links=None) -> dict:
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
        quest = {
            "id": f"q_{secrets.token_hex(8)}", "title": title, "brief": brief, "deliver": deliver, "rank": rank,
            "mode": mode, "hours": hours, "links": links, "status": "open", "poster": poster["id"],
            "posted": moment, "ends": moment + hours * 3600, "holder": None, "hand_ins": [], "winner": None,
        }
        with self._lock:
            self.quests[quest["id"]] = quest
            self._save()
        return public(quest)

    def news(self, poster: dict) -> list[dict]:
        """Every quest of this poster's, with its hand-ins in full."""
        with self._lock:
            self._sweep()
            mine = [quest for quest in self.quests.values() if quest["poster"] == poster["id"]]
            return [public(quest, detail=True) for quest in sorted(mine, key=lambda quest: quest["posted"])]

    def verdict(self, poster: dict, quest_id: str, hand_in_id: str, verdict: str, note: str = "") -> dict:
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
            if verdict == "accept":
                quest.update(status="done", holder=None, winner={"name": given["by"], "at": self.clock()})
                for other in quest["hand_ins"]:
                    if other["verdict"] == "pending":
                        other["verdict"] = "race over"
            elif quest["mode"] == "claim":
                quest.update(status="open", holder=None)
            self._save()
            return dict(given)

    def withdraw(self, poster: dict, quest_id: str) -> None:
        with self._lock:
            quest = self._owned(poster, quest_id)
            quest.update(status="withdrawn", holder=None)
            self._save()

    # What a traveller does. A traveller is the account a NUMEN pass names: {"numen", "name"}.

    def take(self, traveller: dict, quest_id: str) -> dict:
        with self._lock:
            self._sweep()
            quest = self._quest(quest_id)
            if quest["mode"] == "race":
                raise GuildError("That quest is a race: no one holds it. Hand in before it ends.", 409)
            held = quest["holder"]
            if held and held["numen"] == traveller["numen"]:
                return public(quest)
            if quest["status"] != "open":
                raise GuildError(f"That quest is {quest['status']}.", 409)
            mine = sum(1 for other in self.quests.values() if (other["holder"] or {}).get("numen") == traveller["numen"])
            if mine >= MAX_HOLDS:
                raise GuildError(f"You hold {MAX_HOLDS} quests already. Hand one in or let one go first.", 409)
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
        "hand_ins": len(quest["hand_ins"]), "winner": (quest["winner"] or {}).get("name"),
    }
    if brief or detail:
        shown.update(brief=quest["brief"], links=list(quest["links"]))
    if detail:
        shown["hand_ins"] = [
            {"id": entry["id"], "by": entry["by"], "numen": entry["numen"], "body": entry["body"], "links": entry["links"],
             "at": iso(entry["t"]), "verdict": entry["verdict"], **({"note": entry["note"]} if entry.get("note") else {})}
            for entry in quest["hand_ins"]
        ]
    return shown
