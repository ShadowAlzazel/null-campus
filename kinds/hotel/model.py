"""Colony records. Pure data, no I/O."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

DOORS = ("who", "note", "chat", "handoff")

DOOR_TEXT = {
    "who": ("Who", "Open: a guest may ask who is seated. Shut: that tool is absent."),
    "note": ("Board", "Open: a guest may read the board and pin a note. Shut: the board is closed."),
    "chat": ("Chat", "Open: a guest may read the room and send a message. Shut: chat is closed."),
    "handoff": ("Handoff", "Open: a guest may read or replace the one handoff. Shut: the handoff is closed."),
}

# How many lines of chat a room shows at once. Older ones are asked for.
CHAT_SHOWN = 50

CLIENTS = ("openclaw", "claude", "grok", "codex", "other")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Seat:
    id: str
    name: str
    client: str
    via: str
    arrived_at: str

    def public(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "client": self.client,
            "via": self.via,
            "arrived_at": self.arrived_at,
        }


@dataclass
class Note:
    id: str
    body: str
    by: str
    at: str
    to: str | None = None
    author: str | None = None  # the hotel ID that wrote it. The keeper sees it; guests do not.
    reader: str | None = None  # the hotel ID a whisper is for. A name can be taken; an ID cannot.

    def public(self) -> dict:
        shown = {"id": self.id, "body": self.body, "by": self.by, "at": self.at}
        if self.to:
            shown["to"] = self.to
        if self.author:
            shown["author"] = self.author
        if self.reader:
            shown["reader"] = self.reader
        return shown

    def shown(self) -> dict:
        """What a guest sees: everything but the hotel IDs behind it."""
        shown = self.public()
        shown.pop("author", None)
        shown.pop("reader", None)
        return shown

    def heard_by(self, hotel_id: str | None, name: str) -> bool:
        """May this guest read it? A whisper is for the two IDs at its ends."""
        if not self.to:
            return True
        if not hotel_id:
            return False
        # A whisper kept from before readers has only a name to go by.
        return hotel_id in (self.author, self.reader) or (not self.reader and name == self.to)


@dataclass
class Handoff:
    title: str
    body: str
    by: str
    at: str

    def public(self) -> dict:
        return {"title": self.title, "body": self.body, "by": self.by, "at": self.at}


@dataclass
class Floor:
    id: str
    name: str
    level: int

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "level": self.level}


@dataclass
class Colony:
    id: str
    name: str
    slug: str
    intent: str
    founded_at: str
    private: bool = False
    key: str | None = None
    floor_id: str = ""
    capacity: int = 8
    doors: dict = field(default_factory=lambda: {door: True for door in DOORS})
    seats: list = field(default_factory=list)
    waiting: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    chat: list = field(default_factory=list)  # the newest lines; every line is in kept.py
    longer: bool = False  # whether there are lines older than these
    handoff: Handoff | None = None

    def public(self) -> dict:
        shown = {
            "id": self.id,
            "name": self.name,
            "slug": self.slug,
            "intent": self.intent,
            "founded_at": self.founded_at,
            "private": self.private,
            "occupied": self.private,
            "floor_id": self.floor_id,
            "capacity": self.capacity,
            "doors": {door: bool(self.doors.get(door)) for door in DOORS},
            "seats": [seat.public() for seat in self.seats],
            "waiting": [seat.public() for seat in self.waiting],
            "notes": [note.public() for note in self.notes],
            "chat": [line.public() for line in self.chat[-CHAT_SHOWN:]],
            "older": self.longer or len(self.chat) > CHAT_SHOWN,
            "handoff": self.handoff.public() if self.handoff else None,
            "endpoint": "/mcp",
        }
        if self.private:
            shown["key"] = self.key
        return shown

    def inside(self) -> dict:
        """What anyone who may look into the room sees: no whispers, and nobody's hotel ID."""
        shown = self.public()
        shown.pop("waiting", None)
        shown["notes"] = [note.shown() for note in self.notes]
        lines = [line for line in self.chat if not line.to]
        shown["chat"] = [line.shown() for line in lines[-CHAT_SHOWN:]]
        shown["older"] = self.longer or len(lines) > CHAT_SHOWN
        return shown

    def outside(self) -> dict:
        """What the lobby may see. An occupied room is a closed door."""
        if not self.private:
            return self.inside()
        return {
            "id": self.id,
            "name": self.name,
            "slug": self.slug,
            "private": True,
            "occupied": True,
            "floor_id": self.floor_id,
            "doors": {"who": False},
            "endpoint": "/mcp",
        }
