"""The process owns this. The window only reads and asks."""

from __future__ import annotations

import re
import secrets
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from engine import layout
from engine import walk as walks
from engine.graph import Graph
from engine.verbs import Refused
from engine.words import clip, slugify
from kinds.hotel.kept import Kept
from kinds.hotel.model import CHAT_SHOWN, CLIENTS, DOORS, Colony, Floor, Handoff, Note, Seat, now

MAX_SEATS = 12
MAX_NOTES = 40
CHAT_HELD = 200  # lines a room holds in memory, for what is unread. Every line is kept.
NOTE_LIMIT = 500
RESULT_LIMIT = 400  # what a guest did with a handoff, which goes on the board under its title
CHAT_LIMIT = 280
HANDOFF_LIMIT = 500
IDLE_SECONDS = 60 * 60
FORGET_SECONDS = 7 * 24 * 60 * 60  # a guest without a NUMEN is remembered this long after their last call
SEATS_PER_ADDRESS = 3
SHORTEST_KEY = 12
LONGEST_KEY = 128
KEY_TRIES = 10
KEY_WINDOW = 300


def _floor_name(level: int) -> str:
    names = {2: "Second Floor", 3: "Third Floor", 4: "Fourth Floor", 5: "Fifth Floor"}
    return names.get(level, f"Floor {level}")


def _capacity(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = 8
    return max(1, min(MAX_SEATS, number))


def words(value: str, limit: int, kind: str) -> str:
    """Text as written, line breaks kept. Too long is refused, never cut: a cut poem loses its ending."""
    lines = [" ".join(line.split()) for line in str(value).replace("\r\n", "\n").split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if len(text) > limit:
        raise ColonyError(f"{kind} holds up to {limit} characters. This one has {len(text)}. Split it, or say less.")
    return text


def _same(held: str | None, given: str | None) -> bool:
    """Compared as bytes, in constant time: a guest may type letters a key never has."""
    return bool(held and given) and secrets.compare_digest(held.encode("utf-8"), given.strip().encode("utf-8", "surrogatepass"))


def why_cannot_be_key(key: str) -> str:
    """Why the keeper cannot set this as a room's key, or "" when they can. It must survive a web header."""
    if not SHORTEST_KEY <= len(key) <= LONGEST_KEY:
        return f"A key has {SHORTEST_KEY} to {LONGEST_KEY} characters. This one has {len(key)}."
    if not re.fullmatch(r"[!-~]+", key):
        return "A key has plain letters, digits and punctuation, and no spaces."
    if len(set(key)) < 5:
        return "That key repeats itself too much. Use at least 5 different characters."
    return ""


def _stamp(value) -> float:
    """An ISO time as seconds. Anything unreadable counts as long ago."""
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except ValueError:
        return 0.0


class ColonyError(Refused):
    """What the hotel refuses, in words for the guest."""


def _one_seat_per_name(room: dict) -> None:
    """The public list names each guest once, though an app that connects anew sits again; `taken` counts every seat.
    Someone without a pass who takes a verified guest's name stays a line of their own, with no tag."""
    if "seats" in room:
        room["taken"] = len(room["seats"])
    for key in ("seats", "waiting"):
        if key in room:
            listed: set[tuple] = set()
            kept = []
            for seat in room[key]:
                if (seat["name"], "verified" in seat) not in listed:
                    listed.add((seat["name"], "verified" in seat))
                    kept.append(seat)
            room[key] = kept


class Store:
    def __init__(
        self,
        path: Path | None = None,
        lobby_name: str = "Lobby",
        idle_seconds: float = IDLE_SECONDS,
        seats_per_address: int = SEATS_PER_ADDRESS,
        timed: bool = False,
        clock=time.time,
        sleep=time.sleep,
        penthouse: bool = False,
        rooms: dict[str, dict] | None = None,
    ):
        self.path = path
        self.timed = timed  # walking takes the plan's seconds; otherwise go arrives at once
        self.rooms = rooms or {}  # what colony.toml says of rooms, by slug. What it says there, only it changes.
        self.clock, self.sleep = clock, sleep
        # A seat held by an ID that has called nothing for this long is freed. 0 keeps seats forever.
        self.idle_seconds = idle_seconds
        # One address holds at most this many seats. A newcomer past that frees the address's quietest.
        self.seats_per_address = seats_per_address
        self.lobby_name = clip(lobby_name, 48) or "Lobby"
        self.penthouse = penthouse
        self._lock = threading.RLock()
        self.colonies: dict[str, Colony] = {}
        self.floors: dict[str, Floor] = {}
        # A hotel ID is the MCP session id, kept on disk. ids: who was given one. sessions: the seat they hold.
        # waiters: the place they hold in a full room's queue. Both point at (room id, seat id).
        self.ids: dict[str, dict] = {}
        self.sessions: dict[str, tuple[str, str]] = {}
        self.waiters: dict[str, tuple[str, str]] = {}
        # walks: who is on their way, as {to, name, legs, started}. They hold no seat until they arrive.
        self.walks: dict[str, dict] = {}
        self._key_tries: dict[str, deque] = {}
        self.kept = Kept(path)
        self._load(self.kept.state(newest=CHAT_HELD + 1))
        if self._ensure() | self._as_written():
            self._save()

    def _load(self, raw: dict) -> None:
        for item in raw.get("floors", []):
            floor = Floor(id=item["id"], name=item["name"], level=int(item.get("level") or 1))
            self.floors[floor.id] = floor
        for item in raw.get("colonies", []):
            colony = Colony(
                id=item["id"],
                name=item["name"],
                slug=item["slug"],
                intent=item.get("intent", ""),
                founded_at=item.get("founded_at") or now(),
                private=bool(item.get("private")),
                key=item.get("key"),
                floor_id=item.get("floor_id") or "",
                capacity=_capacity(item.get("capacity", 8)),
                doors={door: bool(item.get("doors", {}).get(door, door != "who" or not item.get("private"))) for door in DOORS},
            )
            if colony.private:
                colony.doors["who"] = False
            for seat in item.get("seats", []):
                colony.seats.append(Seat(**seat))
            for seat in item.get("waiting", []):
                colony.waiting.append(Seat(**seat))
            for note in item.get("notes", []):
                colony.notes.append(Note(**note))
            for line in item.get("chat", []):
                colony.chat.append(Note(**line))
            self._hold(colony)
            hand = item.get("handoff")
            if hand:
                colony.handoff = Handoff(**hand)
            self.colonies[colony.id] = colony
        kept = raw.get("hotel_ids") or {}
        self.ids = {key: dict(value) for key, value in (kept.get("ids") or {}).items()}
        for table, held in ((self.sessions, "seats"), (self.waiters, "waiting")):
            for key, (colony_id, seat_id) in (kept.get(held) or {}).items():
                colony = self.colonies.get(colony_id)
                if colony and any(seat.id == seat_id for seat in getattr(colony, held)):
                    table[key] = (colony_id, seat_id)
        self.walks = {key: walk for key, walk in (kept.get("walking") or {}).items() if walk.get("to") in self.colonies}

    def _save(self, room: str = "", line: dict | None = None) -> None:
        self.kept.save({
            "floors": [floor.public() for floor in self._ordered_floors()],
            "colonies": [colony.public() for colony in self.colonies.values()],
            "hotel_ids": {
                "ids": self.ids,
                "seats": {key: list(value) for key, value in self.sessions.items()},
                "waiting": {key: list(value) for key, value in self.waiters.items()},
                "walking": self.walks,
            },
        }, room, line)

    def _id(self, prefix: str) -> str:
        return f"{prefix}_{secrets.token_hex(4)}"

    def _ordered_floors(self) -> list[Floor]:
        return sorted(self.floors.values(), key=lambda floor: floor.level)

    def _first_upper(self) -> Floor:
        upper = [floor for floor in self.floors.values() if floor.level > 1]
        if upper:
            return sorted(upper, key=lambda floor: floor.level)[0]
        floor = Floor(id=self._id("f"), name="Second Floor", level=2)
        self.floors[floor.id] = floor
        return floor

    def _lobby_floor(self) -> Floor:
        return next(floor for floor in self.floors.values() if floor.level == 1)

    def _lobby_colony(self) -> Colony | None:
        lobby = self._lobby_floor()
        seated = [colony for colony in self.colonies.values() if colony.floor_id == lobby.id]
        if not seated:
            return None
        return min(seated, key=lambda colony: colony.founded_at)

    def _ensure(self) -> bool:
        """The lobby always stands. It is the first floor and it is one room."""
        changed = False
        if not any(floor.level == 1 for floor in self.floors.values()):
            lobby = Floor(id=self._id("f"), name="Lobby", level=1)
            self.floors[lobby.id] = lobby
            changed = True
        lobby = self._lobby_floor()
        on_lobby = [colony for colony in self.colonies.values() if colony.floor_id == lobby.id]
        if not on_lobby:
            colony_id = self._id("c")
            room = Colony(
                id=colony_id,
                name=self.lobby_name,
                slug=slugify(self.lobby_name),
                intent="You enter here.",
                founded_at=now(),
                floor_id=lobby.id,
            )
            self.colonies[colony_id] = room
            on_lobby = [room]
            changed = True
        if len(on_lobby) > 1:
            keep = min(on_lobby, key=lambda colony: colony.founded_at)
            for extra in on_lobby:
                if extra is keep:
                    continue
                extra.floor_id = self._first_upper().id
            changed = True
        room = self._lobby_colony()
        if room.name != self.lobby_name:
            room.name = self.lobby_name
            changed = True
        if self.penthouse and self._ensure_penthouse():
            changed = True
        return changed

    def _penthouse_floor(self) -> Floor | None:
        """The Penthouse, known by its room, so it stays on top when the keeper adds a floor."""
        room = next((colony for colony in self.colonies.values() if colony.slug == "penthouse"), None)
        floor = self.floors.get(room.floor_id) if room else None
        return floor if floor and floor.name == "Penthouse" else None

    def _ensure_penthouse(self) -> bool:
        """The keeper's private home: a top floor that is one locked room. Once made, the keeper's changes to it stay."""
        if any(floor.name == "Penthouse" for floor in self.floors.values()) or any(
            colony.slug == "penthouse" for colony in self.colonies.values()
        ):
            return False
        self._first_upper()
        level = max(floor.level for floor in self.floors.values()) + 1
        floor = Floor(id=self._id("f"), name="Penthouse", level=level)
        self.floors[floor.id] = floor
        self._stand("Penthouse", "penthouse", "The keeper's home.", floor, private=True)
        return True

    def _stand(self, name: str, slug: str, intent: str, floor: Floor, private: bool = False, capacity=8) -> Colony:
        """A new room, locked with a random key if it is private."""
        colony_id = self._id("c")
        while colony_id in self.colonies:
            colony_id = self._id("c")
        colony = Colony(
            id=colony_id,
            name=name,
            slug=slug,
            intent=intent,
            founded_at=now(),
            private=private,
            key=secrets.token_urlsafe(24) if private else None,
            floor_id=floor.id,
            capacity=_capacity(capacity),
            doors={door: not (private and door == "who") for door in DOORS},
        )
        self.colonies[colony_id] = colony
        return colony

    def _floor_at(self, level: int) -> Floor:
        """The floor at this level, made if it is not there. The Penthouse moves up to stay on top."""
        top = self._penthouse_floor()
        if top and top.level <= level:
            top.level = level + 1
        floor = next((floor for floor in self.floors.values() if floor.level == level), None)
        if not floor:
            floor = Floor(id=self._id("f"), name=_floor_name(level), level=level)
            self.floors[floor.id] = floor
        return floor

    def _named(self, slug: str) -> Colony | None:
        lobby = self._lobby_colony()
        return next((colony for colony in self.colonies.values() if colony.slug == slug and colony is not lobby), None)

    def _as_written(self) -> bool:
        """Every room colony.toml names stands as it says. A room taken out of the file stays, and is the window's again."""
        before = [vars(item).copy() for table in (self.floors, self.colonies) for item in table.values()]
        for slug, said in self.rooms.items():
            colony = self._named(slug)
            if not colony:
                floor = self._floor_at(said.get("floor", 2))
                name = clip(said.get("name", slug.replace("-", " ").title()), 48)
                colony = self._stand(name, slug, "", floor, private=bool(said.get("locked")))
            if "floor" in said and self._level(colony) != said["floor"]:
                colony.floor_id = self._floor_at(said["floor"]).id
            colony.name = clip(said.get("name", colony.name), 48)
            colony.intent = clip(said.get("about", colony.intent), 160)
            colony.capacity = _capacity(said.get("seats", colony.capacity))
            if said.get("locked") and not colony.private:
                colony.private, colony.key = True, secrets.token_urlsafe(24)
                colony.doors["who"] = False
            self._promote(colony)
        return before != [vars(item) for table in (self.floors, self.colonies) for item in table.values()]

    def _why_cannot_change(self, colony: Colony, setting: str) -> str:
        """What colony.toml says of a room is changed there, or the next start would undo it."""
        said = self.rooms.get(colony.slug, {})
        if said.get(setting, False) is False or colony is not self._named(colony.slug):
            return ""
        return f"colony.toml says this under [hotel.rooms.{colony.slug}]: {setting}. Change it there, then restart."

    def _tree(self, outside: bool) -> list[dict]:
        floors = []
        for floor in self._ordered_floors():
            rooms = [colony for colony in self.colonies.values() if colony.floor_id == floor.id]
            rooms.sort(key=lambda colony: colony.name.lower())
            if floor.level == 1:
                colony = self._lobby_colony()
                shown = colony.outside() if outside else colony.public()
                floors.append({**floor.public(), "kind": "lobby", "lobby": shown, "rooms": []})
                continue
            floors.append(
                {
                    **floor.public(),
                    "kind": "hall",
                    "rooms": [colony.outside() if outside else colony.public() for colony in rooms],
                }
            )
        return floors

    def _guests(self, outside: bool) -> list[dict]:
        """Everyone in the hotel, and the room they are in. Occupied rooms stay shut to the outside."""
        lobby = self._lobby_colony()
        held = {seat_id: key for table in (self.sessions, self.waiters) for key, (_room, seat_id) in table.items()}
        guests = []
        for colony in self.colonies.values():
            if outside and colony.private:
                continue
            floor = self.floors.get(colony.floor_id)
            place = {
                "room": colony.name,
                "room_id": colony.id,
                "floor": floor.name if floor else "",
                "floor_id": colony.floor_id,
                "level": floor.level if floor else 0,
                "lobby": colony is lobby,
                "occupied": colony.private,
            }
            for waiting, seats in ((False, colony.seats), (True, colony.waiting)):
                for seat in seats:
                    shown = {**seat.public(), **place, "waiting": waiting}
                    if not outside and seat.id in held:
                        shown["hotel_id"] = held[seat.id]
                    guests.append(shown)
        guests.sort(key=lambda guest: (not guest["lobby"], guest["level"], guest["room"].lower(), guest["arrived_at"]))
        return guests

    def snapshot(self) -> dict:
        with self._lock:
            if self._ensure() | self._settle() | self._sweep():
                self._save()
            floors = self._tree(outside=True)
            colonies = [colony.outside() for colony in self.colonies.values()]
            lobbies = [floor["lobby"] for floor in floors if floor.get("lobby")]
            upstairs = [room for floor in floors for room in floor["rooms"]]
            everyone = self._guests(outside=True)
            self._tag(everyone, *(room.get("seats", []) for room in lobbies + upstairs + colonies))
            for room in lobbies + colonies:
                _one_seat_per_name(room)
            guests, seen = [], set()
            for guest in everyone:
                line = (guest["room_id"], guest["name"], "verified" in guest)
                if line not in seen:
                    seen.add(line)
                    guests.append(guest)
            return {"floors": floors, "colonies": colonies, "guests": guests}

    def keeper(self) -> dict:
        with self._lock:
            if self._ensure() | self._settle() | self._sweep():
                self._save()
            return {"floors": self._tree(outside=False), "guests": self._guests(outside=False)}

    def lobby_id(self) -> str:
        with self._lock:
            if self._ensure():
                self._save()
            return self._lobby_colony().id

    def set_lobby_name(self, name: str) -> None:
        with self._lock:
            self.lobby_name = clip(name, 48) or "Lobby"
            if self._ensure():
                self._save()

    def add_floor(self, name: str = "") -> Floor:
        with self._lock:
            self._ensure()
            top = self._penthouse_floor()
            below = [floor.level for floor in self.floors.values() if floor is not top]
            level = max(below) + 1
            if top:
                top.level = level + 1
            name = clip(name, 48) or _floor_name(level)
            floor = Floor(id=self._id("f"), name=name, level=level)
            self.floors[floor.id] = floor
            self._save()
            return floor

    def rename_floor(self, floor_id: str, name: str) -> Floor:
        name = clip(name, 48)
        if not name:
            raise ColonyError("A floor needs a name.")
        with self._lock:
            floor = self.floors.get(floor_id)
            if not floor:
                raise ColonyError("No floor there.", 404)
            floor.name = name
            self._save()
            return floor

    def remove_floor(self, floor_id: str) -> None:
        with self._lock:
            floor = self.floors.get(floor_id)
            if not floor:
                raise ColonyError("No floor there.", 404)
            if floor.level == 1:
                raise ColonyError("The lobby's floor stays.")
            if any(colony.floor_id == floor_id for colony in self.colonies.values()):
                raise ColonyError("That floor has rooms. Dissolve them first.")
            del self.floors[floor_id]
            self._save()

    def found(self, name: str, intent: str, private: bool = False, capacity: int = 8, floor_id: str | None = None) -> Colony:
        name = clip(name, 48)
        if not name:
            raise ColonyError("A colony needs a name.")
        intent = clip(intent, 160)
        with self._lock:
            self._ensure()
            if floor_id:
                floor = self.floors.get(floor_id)
                if not floor:
                    raise ColonyError("No floor there.", 404)
                if floor.level == 1:
                    raise ColonyError("The lobby is the first floor. Rooms go on the floors above it.")
            else:
                floor = self._first_upper()
            slug = slugify(name)
            if slug in {colony.slug for colony in self.colonies.values()}:
                slug = f"{slug[:24]}-{secrets.token_hex(2)}"
            colony = self._stand(name, slug, intent, floor, private, capacity)
            self._save()
            return colony

    def get(self, colony_id: str) -> Colony:
        colony = self.colonies.get(colony_id)
        if not colony:
            raise ColonyError("No colony at that address.", 404)
        return colony

    def dissolve(self, colony_id: str) -> None:
        with self._lock:
            self.get(colony_id)
            if colony_id == self._lobby_colony().id:
                raise ColonyError("The lobby stays. Rename the hotel to rename it.")
            room = self.colonies[colony_id]
            if room is self._named(room.slug) and room.slug in self.rooms:
                raise ColonyError(f"colony.toml names this room. Take [hotel.rooms.{room.slug}] out of it and restart first.")
            del self.colonies[colony_id]
            self.sessions = {
                key: value for key, value in self.sessions.items() if value[0] != colony_id
            }
            self.waiters = {
                key: value for key, value in self.waiters.items() if value[0] != colony_id
            }
            self._save()

    def rename(self, colony_id: str, name: str) -> Colony:
        return self.update(colony_id, name=name)

    def update(self, colony_id: str, name: str | None = None, intent: str | None = None, capacity=None) -> Colony:
        """The keeper's edit. Each field is optional. The lobby takes its name from the hotel."""
        if name is not None:
            name = clip(name, 48)
            if not name:
                raise ColonyError("A room needs a name.")
        with self._lock:
            colony = self.get(colony_id)
            for setting, given, held in (
                ("name", name, colony.name),
                ("about", None if intent is None else clip(intent, 160), colony.intent),
                ("seats", None if capacity is None else _capacity(capacity), colony.capacity),
            ):
                if given is not None and given != held and (why := self._why_cannot_change(colony, setting)):
                    raise ColonyError(why)
            if name is not None and name != colony.name:
                if colony is self._lobby_colony():
                    raise ColonyError("The lobby takes the hotel's name. Rename the hotel.")
                colony.name = name
            if intent is not None:
                colony.intent = clip(intent, 160)
            if capacity is not None:
                colony.capacity = _capacity(capacity)
                self._promote(colony)
            self._save()
            return colony

    def set_capacity(self, colony_id: str, capacity: int) -> Colony:
        return self.update(colony_id, capacity=capacity)

    def set_door(self, colony_id: str, door: str, open_: bool) -> Colony:
        if door not in DOORS:
            raise ColonyError("That is not a door.")
        with self._lock:
            colony = self.get(colony_id)
            if colony.private and door == "who" and open_:
                raise ColonyError("The who door stays shut. This room is occupied.")
            colony.doors[door] = bool(open_)
            self._save()
            return colony

    def lock(self, colony_id: str, key: str = "") -> Colony:
        """The keeper locks a room, or changes its key: to this one, or a new random one. Who is inside stays."""
        key = key.strip()
        if key and (why := why_cannot_be_key(key)):
            raise ColonyError(why)
        with self._lock:
            colony = self.get(colony_id)
            if colony is self._lobby_colony():
                raise ColonyError("The lobby stays open. Guests enter there.")
            if key and any(_same(other.key, key) for other in self.colonies.values() if other is not colony):
                raise ColonyError("Another room has that key. A key opens one room.")
            colony.private, colony.key = True, key or secrets.token_urlsafe(24)
            colony.doors["who"] = False
            self._save()
            return colony

    def unlock(self, colony_id: str) -> Colony:
        """Anyone may come in, and read the board and all the chat but whispers."""
        with self._lock:
            colony = self.get(colony_id)
            if colony.private:
                if why := self._why_cannot_change(colony, "locked"):
                    raise ColonyError(why)
                colony.private, colony.key = False, None
                colony.doors["who"] = True
                self._save()
            return colony

    def _check_key_limit(self, address: str | None) -> None:
        bucket = address or "*"
        moment = self.clock()
        held = self._key_tries.get(bucket)
        if not held:
            return
        while held and moment - held[0] > KEY_WINDOW:
            held.popleft()
        if len(held) >= KEY_TRIES:
            raise ColonyError("Too many wrong room keys. Wait a little before trying again.", 429)

    def _record_wrong_key(self, address: str | None) -> None:
        bucket = address or "*"
        moment = self.clock()
        held = self._key_tries.setdefault(bucket, deque())
        while held and moment - held[0] > KEY_WINDOW:
            held.popleft()
        held.append(moment)

    def by_key(self, key: str, address: str | None = None) -> Colony:
        secret = key.strip()
        with self._lock:
            self._check_key_limit(address)
            if not secret:
                self._record_wrong_key(address)
                raise ColonyError("This room is occupied.", 401)
            matched = None
            for colony in self.colonies.values():
                if colony.private and _same(colony.key, secret):
                    matched = colony
            if matched is not None:
                return matched
            self._record_wrong_key(address)
        raise ColonyError("That key does not open a room.", 404)

    def key_ok(self, colony: Colony, key: str | None, address: str | None = None) -> bool:
        if not colony.private:
            return True
        with self._lock:
            if address is not None:
                self._check_key_limit(address)
            ok = _same(colony.key, key)
            if not ok and address is not None:
                self._record_wrong_key(address)
            return ok

    def seat(self, colony_id: str, name: str, client: str, via: str) -> tuple[Colony, Seat]:
        name = clip(name, 32)
        if not name:
            raise ColonyError("A guest needs a name.")
        client = clip(client, 32) or "other"
        if via == "window" and client not in CLIENTS:
            client = "other"
        with self._lock:
            colony = self.get(colony_id)
            limit = min(MAX_SEATS, colony.capacity)
            if len(colony.seats) >= limit:
                raise ColonyError("The room is full.")
            guest = Seat(
                id=self._id("s"),
                name=name,
                client=client,
                via=via,
                arrived_at=now(),
            )
            colony.seats.append(guest)
            self._save()
            return colony, guest

    def id_for(self, account: str, name: str) -> tuple[str, bool]:
        """The one hotel ID of a NUMEN account, and whether it is new."""
        with self._lock:
            held = next((key for key, record in self.ids.items() if record.get("numen") == account), None)
            if held:
                return held, False
            issued = self.new_id()
            self.ids[issued] = {"name": name, "since": now(), "numen": account}
            self._save()
            return issued, True

    def account_of(self, hotel_id: str | None) -> str | None:
        with self._lock:
            return (self.ids.get(hotel_id or "") or {}).get("numen")

    def _accounts(self) -> dict[str, str]:
        return {seat: self.ids[key]["numen"] for held in (self.sessions, self.waiters)
                for key, (_room, seat) in held.items() if self.ids.get(key, {}).get("numen")}

    def seated_accounts(self) -> dict[str, str]:
        """{seat id: NUMEN account}, for the seats whose guest came with a pass."""
        with self._lock:
            return self._accounts()

    def _tag(self, *lists: list[dict]) -> None:
        """Says `verified` of each guest who came with a pass, and never which account it is."""
        accounts = self._accounts()
        for seat in (seat for seats in lists for seat in seats):
            if seat["id"] in accounts:
                seat["verified"] = True

    def verified(self, room: dict) -> dict:
        """A room about to be shown, its verified guests tagged. The tag is worked out, never kept."""
        with self._lock:
            self._tag(room.get("seats", []), room.get("waiting", []))
        return room

    def new_id(self) -> str:
        return f"g_{secrets.token_hex(16)}"

    def arrive(
        self, colony_id: str, name: str, client: str, session_id: str | None, address: str | None = None
    ) -> tuple[str, Seat | int, str | None]:
        """A guest knocks with their hotel ID. ('seat', seat, id) or ('wait', place, id).

        A seat or a place in the queue belongs to an ID, not a name. Two guests may share a name.
        """
        name = clip(name, 32)
        if not name:
            raise ColonyError("A guest needs a name.")
        client = clip(client, 32) or "other"
        with self._lock:
            self.walks.pop(session_id or "", None)
            return self._arrive(colony_id, name, client, session_id, address)

    def _arrive(self, colony_id, name, client, session_id, address=None) -> tuple[str, Seat | int, str | None]:
        colony = self.get(colony_id)
        self._promote(colony)
        issued = session_id or self.new_id()
        record = self.ids.setdefault(issued, {"name": name, "since": now()})
        record["active"] = time.time()
        if address:
            record["from"] = address
        bound = self.sessions.get(issued)
        if bound and bound[0] == colony_id:
            seat = next((item for item in colony.seats if item.id == bound[1]), None)
            if seat:
                return "seat", seat, issued
        waited = self.waiters.get(issued)
        if waited and waited[0] == colony_id:
            for index, person in enumerate(colony.waiting):
                if person.id == waited[1]:
                    return "wait", index + 1, issued
        self._make_room_for(issued, record.get("from"))
        limit = min(MAX_SEATS, colony.capacity)
        if len(colony.seats) >= limit or colony.waiting:
            if len(colony.waiting) >= 24:
                raise ColonyError("The lobby is full.")
            person = Seat(id=self._id("s"), name=name, client=client, via="lobby", arrived_at=now())
            colony.waiting.append(person)
            self.waiters[issued] = (colony_id, person.id)
            self._save()
            return "wait", len(colony.waiting), issued
        guest = Seat(id=self._id("s"), name=name, client=client, via="endpoint", arrived_at=now())
        colony.seats.append(guest)
        self.sessions[issued] = (colony_id, guest.id)
        self._save()
        return "seat", guest, issued

    def clear_seat(self, colony_id: str, seat_id: str) -> Colony:
        with self._lock:
            colony = self.get(colony_id)
            before = len(colony.seats)
            colony.seats = [seat for seat in colony.seats if seat.id != seat_id]
            if len(colony.seats) == before:
                raise ColonyError("That seat is already empty.", 404)
            self.sessions = {
                key: value
                for key, value in self.sessions.items()
                if not (value[0] == colony_id and value[1] == seat_id)
            }
            self._promote(colony)
            self._save()
            return colony

    def locate(self, session_id: str | None) -> tuple[str, str, bool] | None:
        """Where a session is: (room id, guest name, waiting)."""
        if not session_id:
            return None
        with self._lock:
            bound = self.sessions.get(session_id)
            if bound:
                colony = self.colonies.get(bound[0])
                seat = next((item for item in colony.seats if item.id == bound[1]), None) if colony else None
                if seat:
                    return colony.id, seat.name, False
            waited = self.waiters.get(session_id)
            colony = self.colonies.get(waited[0]) if waited else None
            person = next((item for item in colony.waiting if item.id == waited[1]), None) if colony else None
            if person:
                return colony.id, person.name, True
            return None

    def leave(self, session_id: str) -> None:
        """A guest walks out of the room they are in, or out of the queue for one."""
        with self._lock:
            self._leave(session_id)
            self._save()

    def _leave(self, session_id: str) -> None:
        self.walks.pop(session_id, None)
        bound = self.sessions.pop(session_id, None)
        if bound and bound[0] in self.colonies:
            colony = self.colonies[bound[0]]
            colony.seats = [seat for seat in colony.seats if seat.id != bound[1]]
            self._promote(colony)
        waited = self.waiters.pop(session_id, None)
        if waited and waited[0] in self.colonies:
            colony = self.colonies[waited[0]]
            colony.waiting = [seat for seat in colony.waiting if seat.id != waited[1]]

    def _make_room_for(self, hotel_id: str, address: str | None) -> None:
        """One address does not fill the hotel. Past its share, its quietest guest gets up. A NUMEN account
        has one seat whatever its address, and apps on the web all come from their maker's few."""
        if not address or self.seats_per_address <= 0 or self.ids.get(hotel_id, {}).get("numen"):
            return
        held = [
            key
            for key in {*self.sessions, *self.waiters, *self.walks}
            if key != hotel_id and (record := self.ids.get(key, {})).get("from") == address and not record.get("numen")
        ]
        held.sort(key=lambda key: self.ids[key].get("active", 0))
        while len(held) >= self.seats_per_address:
            self._leave(held.pop(0))

    def touch(self, hotel_id: str | None, address: str | None = None) -> None:
        """A guest did something. The idle clock starts again."""
        if not hotel_id:
            return
        with self._lock:
            record = self.ids.get(hotel_id)
            if record is None:
                return
            moment = time.time()
            stale = moment - record.get("active", 0) > 60
            record["active"] = moment
            if address and record.get("from") != address:
                record["from"] = address
                stale = True
            if stale:
                self._save()

    def known(self, hotel_id: str | None) -> dict | None:
        with self._lock:
            record = self.ids.get(hotel_id) if hotel_id else None
            return dict(record) if record else None

    def sweep(self, moment: float | None = None) -> None:
        with self._lock:
            if self._settle() | self._sweep(moment):
                self._save()

    def _sweep(self, moment: float | None = None) -> bool:
        """Free the seats of guests who went quiet. Seats the keeper placed from the window stay."""
        moment = time.time() if moment is None else moment
        if self.idle_seconds <= 0:
            return self._forget(moment - FORGET_SECONDS)
        cutoff = moment - self.idle_seconds
        changed = False
        for key in [*self.sessions, *self.waiters]:
            record = self.ids.get(key)
            if record is not None and record.get("active", _stamp(record.get("since"))) < cutoff:
                self._leave(key)
                changed = True
        held = {seat_id for _room, seat_id in [*self.sessions.values(), *self.waiters.values()]}
        for colony in self.colonies.values():
            # Seats from before hotel IDs, or whose ID is gone, go by when they sat down.
            keep = [
                seat
                for seat in colony.seats
                if seat.via == "window" or seat.id in held or _stamp(seat.arrived_at) >= cutoff
            ]
            waiting = [seat for seat in colony.waiting if seat.id in held or _stamp(seat.arrived_at) >= cutoff]
            if len(keep) != len(colony.seats) or len(waiting) != len(colony.waiting):
                colony.seats, colony.waiting = keep, waiting
                self._promote(colony)
                changed = True
        return self._forget(moment - FORGET_SECONDS) or changed

    def _forget(self, cutoff: float) -> bool:
        """Most apps get a new hotel ID each time they connect, and never come back with the old one."""
        here = {*self.sessions, *self.waiters, *self.walks}
        gone = [key for key, record in self.ids.items() if key not in here and not record.get("numen")
                and record.get("active", _stamp(record.get("since"))) < cutoff]
        for key in gone:
            del self.ids[key]
        return bool(gone)

    def unread(self, hotel_id: str, room_id: str, name: str, limit: int = 10) -> list[dict]:
        """Chat this guest has not seen in this room, then marked seen. Their own lines are left out."""
        with self._lock:
            record = self.ids.get(hotel_id)
            colony = self.colonies.get(room_id)
            if record is None or colony is None or not colony.doors.get("chat") or not colony.chat:
                return []
            seen = record.setdefault("seen", {})
            ids = [line.id for line in colony.chat]
            fresh = self._fresh(hotel_id, colony, name)
            if seen.get(room_id) != ids[-1]:
                seen[room_id] = ids[-1]
                self._save()
            return [line.shown() for line in fresh[-limit:]]

    def _fresh(self, hotel_id: str, colony: Colony, name: str) -> list[Note]:
        seen = self.ids[hotel_id].get("seen", {}).get(colony.id)
        ids = [line.id for line in colony.chat]
        start = ids.index(seen) + 1 if seen in ids else 0
        return [line for line in colony.chat[start:] if (line.author or line.by) not in (hotel_id, name) and line.heard_by(hotel_id, name)]

    def has_unread(self, hotel_id: str, room_id: str, name: str) -> bool:
        """Is there chat this guest has not seen? Marks nothing."""
        with self._lock:
            record = self.ids.get(hotel_id)
            colony = self.colonies.get(room_id)
            if record is None or colony is None or not colony.doors.get("chat"):
                return False
            return bool(self._fresh(hotel_id, colony, name))

    def since(self, hotel_id: str, room_id: str, name: str) -> dict:
        """The notes and the handoff this guest has not seen in this room, then marked seen.

        Their own are left out. Unread chat is unread(), kept apart because every call delivers it.
        """
        with self._lock:
            record = self.ids.get(hotel_id)
            colony = self.colonies.get(room_id)
            if record is None or colony is None:
                return {"notes": [], "handoff": None}
            changed = False
            notes = []
            if colony.doors.get("note") and colony.notes:
                seen = record.setdefault("notes_seen", {})
                ids = [note.id for note in colony.notes]
                start = ids.index(seen[room_id]) + 1 if seen.get(room_id) in ids else 0
                notes = [note.shown() for note in colony.notes[start:] if (note.author or note.by) not in (hotel_id, name)]
                if seen.get(room_id) != ids[-1]:
                    seen[room_id], changed = ids[-1], True
            handoff = None
            hand = colony.handoff
            if colony.doors.get("handoff") and hand:
                seen = record.setdefault("handoff_seen", {})
                if seen.get(room_id) != hand.at:
                    seen[room_id], changed = hand.at, True
                    if hand.by != name:
                        handoff = hand.public()
            if changed:
                self._save()
            return {"notes": notes, "handoff": handoff}

    def instructed(self, hotel_id: str | None) -> bool:
        """Has this guest had the full instructions? Marks it so, the first time."""
        with self._lock:
            record = self.ids.get(hotel_id) if hotel_id else None
            if record is None:
                return False
            if record.get("instructed"):
                return True
            record["instructed"] = True
            self._save()
            return False

    def find_room(self, query: str) -> Colony:
        """A room by id, name, or slug. "lobby" is the lobby."""
        text = " ".join(query.split()).lower()
        if not text:
            raise ColonyError("Name a room.")
        with self._lock:
            self._ensure()
            if text in ("lobby", "the lobby"):
                return self._lobby_colony()
            if query.strip() in self.colonies:
                return self.colonies[query.strip()]
            matches = [
                colony
                for colony in self.colonies.values()
                if colony.name.lower() == text or colony.slug == text
            ]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise ColonyError("More than one room has that name. Use its id: look at rooms.")
        raise ColonyError("No room by that name. Look at rooms to see them all.", 404)

    def _plan(self) -> dict:
        """Oldest room first, so a new one moves no other."""
        lobby = self._lobby_colony()
        upstairs = sorted((colony for colony in self.colonies.values() if colony is not lobby), key=lambda colony: colony.founded_at)
        id_of = {colony.slug: colony.id for colony in upstairs}
        near = {id_of[slug]: id_of.get(said.get("near")) for slug, said in self.rooms.items()}
        return layout.plan([{"id": colony.id, "name": colony.name, "floor": self._level(colony), "near": near.get(colony.id)}
                            for colony in [lobby, *upstairs]])

    def plan(self) -> dict:
        """The hotel as a graph, for a space people see drawn. A locked room says only that it is there."""
        with self._lock:
            plan = self._plan()
            for room in plan["rooms"]:
                room["locked"] = room["id"] in self.colonies and self.colonies[room["id"]].private
            return plan

    def _level(self, colony: Colony) -> int:
        floor = self.floors.get(colony.floor_id)
        return floor.level if floor else 1

    def level_of(self, room_id: str) -> int:
        with self._lock:
            return self._level(self.get(room_id))

    def distances(self, room_id: str) -> dict[str, int]:
        """Walk seconds from a room to every other room."""
        with self._lock:
            reached = Graph(self._plan()).distances(room_id)
            return {key: reached[key] for key in self.colonies}

    def walk_to(self, hotel_id: str, target_id: str) -> dict:
        """Set off for a room along the shortest walk. Untimed, or with nowhere to walk, arrive at once."""
        with self._lock:
            target = self.get(target_id)
            graph = Graph(self._plan())
            moment = self.clock()
            walk = self.walks.get(hotel_id)
            if walk:
                if walk["to"] == target_id:
                    return {"arrived": False, **self._shown(walk, moment)}
                legs, started = walks.set_off(graph, "", target_id, moment, walk)
                name = walk["name"]
            else:
                bound = self.sessions.get(hotel_id) or self.waiters.get(hotel_id)
                if not bound:
                    raise ColonyError("You have not entered the hotel. Call initialize first, or pass your hotel ID.")
                colony = self.colonies[bound[0]]
                seat = next(item for item in [*colony.seats, *colony.waiting] if item.id == bound[1])
                legs, started = walks.set_off(graph, colony.id, target_id, moment)
                name = seat.name
            self._leave(hotel_id)
            if not self.timed or not legs:
                kind, held, _issued = self._arrive(target.id, name, name, hotel_id)
                self._save()
                return {"arrived": True, "kind": kind, "held": held}
            walk = {"to": target.id, "name": name, "legs": legs, "started": started}
            self.walks[hotel_id] = walk
            self._save()
            return {"arrived": False, **self._shown(walk, moment)}

    def walking(self, hotel_id: str | None) -> dict | None:
        """Where a guest on their way is, or None."""
        with self._lock:
            walk = self.walks.get(hotel_id or "")
            return self._shown(walk, self.clock()) if walk else None

    def _shown(self, walk: dict, moment: float) -> dict:
        return walks.shown(walk, self.colonies[walk["to"]].name, moment)

    def _settle(self) -> bool:
        """Everyone whose walk is over arrives: a seat if there is one, the line if not. Untimed, every walk is over."""
        moment = self.clock()
        done = [key for key, walk in self.walks.items() if not self.timed or walks.is_over(walk, moment)]
        for key in done:
            walk = self.walks.pop(key)
            target = walk["to"] if walk["to"] in self.colonies else self._lobby_colony().id
            kind, held, _issued = self._arrive(target, walk["name"], walk["name"], key)
            self.ids[key]["arrived"] = {"room": self.colonies[target].name, "room_id": target,
                                        "seated": kind == "seat", "place": held if kind == "wait" else None}
        return bool(done)

    def arrival(self, hotel_id: str | None) -> dict | None:
        """The arrival this guest has not been told of yet, once."""
        with self._lock:
            record = self.ids.get(hotel_id or "")
            news = record.pop("arrived", None) if record else None
            if news:
                self._save()
            return news

    def is_waiting(self, session_id: str | None, colony_id: str) -> bool:
        if not session_id:
            return False
        bound = self.waiters.get(session_id)
        return bool(bound and bound[0] == colony_id)

    def _promote(self, colony: Colony) -> None:
        while colony.waiting and len(colony.seats) < min(MAX_SEATS, colony.capacity):
            person = colony.waiting.pop(0)
            person.via = "endpoint"
            person.arrived_at = now()
            colony.seats.append(person)
            for session_id, bound in list(self.waiters.items()):
                if bound == (colony.id, person.id):
                    self.sessions[session_id] = (colony.id, person.id)
                    del self.waiters[session_id]

    def bind_session(self, session_id: str, colony_id: str, seat_id: str) -> None:
        with self._lock:
            self.sessions[session_id] = (colony_id, seat_id)

    def session_seat(self, session_id: str, colony_id: str) -> Seat | None:
        with self._lock:
            bound = self.sessions.get(session_id)
            if not bound or bound[0] != colony_id:
                return None
            colony = self.colonies.get(colony_id)
            if not colony:
                return None
            for seat in colony.seats:
                if seat.id == bound[1]:
                    return seat
            return None

    def leave_note(self, colony_id: str, body: str, by: str, *, guest: bool, author: str | None = None) -> Note:
        body = words(body, NOTE_LIMIT, "A note")
        if not body:
            raise ColonyError("A note needs words.")
        by = clip(by, 32) or "keeper"
        with self._lock:
            colony = self.get(colony_id)
            if guest and not colony.doors.get("note"):
                raise ColonyError("The board is shut.")
            note = Note(id=self._id("n"), body=body, by=by, at=now(), author=author)
            colony.notes.append(note)
            if len(colony.notes) > MAX_NOTES:
                colony.notes = colony.notes[-MAX_NOTES:]
            self._save()
            return note

    def take_note(self, colony_id: str, note_id: str, author: str | None = None) -> Colony:
        """Take a note off the board. A guest may take only their own. The keeper, author None, any."""
        with self._lock:
            colony = self.get(colony_id)
            note = next((item for item in colony.notes if item.id == note_id), None)
            if note is None:
                raise ColonyError("No note by that id on this board.", 404)
            if author is not None and note.author != author:
                raise ColonyError("That note is not yours to take down. Ask the keeper.", 403)
            colony.notes = [item for item in colony.notes if item.id != note_id]
            self._save()
            return colony

    def say(self, colony_id: str, body: str, by: str, *, guest: bool, to: str = "", author: str | None = None) -> Note:
        body = words(body, CHAT_LIMIT, "A chat line")
        if not body:
            raise ColonyError("A message needs words.")
        by = clip(by, 32) or "keeper"
        whispered = clip(to, 32)
        with self._lock:
            colony = self.get(colony_id)
            if guest and not colony.doors.get("chat"):
                raise ColonyError("The chat is shut.")
            reader = self._reader(colony, whispered) if whispered else None
            # A longer id than the rest: a room keeps every line, and no two may share one.
            line = Note(id=f"m_{secrets.token_hex(8)}", body=body, by=by, at=now(), to=whispered or None, author=author, reader=reader)
            colony.chat.append(line)
            self._hold(colony)
            self._save(colony_id, line.public())
            return line

    @staticmethod
    def _hold(colony: Colony) -> None:
        if len(colony.chat) > CHAT_HELD:
            colony.chat, colony.longer = colony.chat[-CHAT_HELD:], True

    def older_chat(self, colony_id: str, before: str, keeper: bool = False) -> dict:
        """The lines of a room just before this one, and whether there are more. The keeper's have whispers and IDs."""
        with self._lock:
            lines, more = self.kept.older(colony_id, before, CHAT_SHOWN, whispers=keeper)
        notes = [Note(**line) for line in lines]
        return {"chat": [note.public() if keeper else note.shown() for note in notes], "older": more}

    def _reader(self, colony: Colony, name: str) -> str | None:
        """The hotel ID seated under this name. None for a seat placed from the window, which has none."""
        seats = [seat for seat in colony.seats if seat.name == name]
        if not seats:
            raise ColonyError("No one seated by that name.")
        if len(seats) > 1:
            raise ColonyError(f"More than one guest here is called {name}, so a whisper could reach the wrong one.")
        return next((key for key, held in self.sessions.items() if held == (colony.id, seats[0].id)), None)

    def set_handoff(
        self, colony_id: str, title: str, body: str, by: str, *, guest: bool, author: str | None = None
    ) -> Handoff:
        title = clip(title, 80)
        body = words(body, HANDOFF_LIMIT, "A handoff")
        if not title or not body:
            raise ColonyError("A handoff needs a title and a body.")
        by = clip(by, 32) or "keeper"
        with self._lock:
            colony = self.get(colony_id)
            if guest and not colony.doors.get("handoff"):
                raise ColonyError("The handoff is shut.")
            holder = self.holder(colony_id)
            if guest and holder and holder[0] != author:
                raise ColonyError(f"{holder[1]} has taken the handoff. Write another when it is done.")
            self._let_go(colony_id)
            colony.handoff = Handoff(title=title, body=body, by=by, at=now())
            self._save()
            return colony.handoff

    def clear_handoff(self, colony_id: str) -> Colony:
        with self._lock:
            colony = self.get(colony_id)
            colony.handoff = None
            self._let_go(colony_id)
            self._save()
            return colony

    def holder(self, colony_id: str) -> tuple[str, str] | None:
        """Who has taken a room's handoff: (hotel ID, name). A guest who has no place in the hotel holds nothing."""
        with self._lock:
            return next(((key, record.get("name") or "guest") for key, record in self.ids.items()
                         if colony_id in record.get("holding", []) and (key in self.sessions or key in self.waiters or key in self.walks)), None)

    def _let_go(self, colony_id: str) -> None:
        """Kept with the guest, not the handoff, so that an older hotel can still open the file."""
        for record in self.ids.values():
            if colony_id in record.get("holding", []):
                record["holding"] = [held for held in record["holding"] if held != colony_id]

    def take_handoff(self, colony_id: str, hotel_id: str) -> Handoff:
        with self._lock:
            colony = self.get(colony_id)
            if not colony.doors.get("handoff"):
                raise ColonyError("The handoff is shut.")
            if not colony.handoff:
                raise ColonyError("There is no handoff here to take.")
            holder = self.holder(colony_id)
            if holder and holder[0] != hotel_id:
                raise ColonyError(f"{holder[1]} has taken it.")
            self._let_go(colony_id)
            self.ids[hotel_id].setdefault("holding", []).append(colony_id)
            self._save()
            return colony.handoff

    def give_handoff(self, colony_id: str, hotel_id: str, by: str, body: str) -> Note | None:
        """Done, with what was done pinned to the board in the handoff's place; or, without words, back for someone else."""
        body = words(body, RESULT_LIMIT, "What you did")
        with self._lock:
            colony = self.get(colony_id)
            if (self.holder(colony_id) or ("",))[0] != hotel_id or not colony.handoff:
                raise ColonyError("You have not taken the handoff of this room.")
            note = None
            if body and not colony.doors.get("note"):
                raise ColonyError("The board is shut, so your words have no place there. Write them as the next handoff, with a title.")
            if body:
                note = self.leave_note(colony_id, f"Done, {colony.handoff.title}: {body}", by, guest=True, author=hotel_id)
                colony.handoff = None
            self._let_go(colony_id)
            self._save()
            return note
