"""The hotel as a building: rooms on floors, seats, chat. The register does not own the room."""

from __future__ import annotations

import os

from building import Building, data, signin
from engine.words import clip
from kinds.hotel import rooms

NAME = "First Light"


class Hotel(Building):
    kind = "hotel"
    trait = "hotel"
    label = "Hotel"
    default_name = NAME
    default_port = 9011
    id_prefix = "h"
    keeper_bytes = 32
    always_local = False  # NULLCOLONY_LISTEN=all opens it, as before

    def fresh(self, record: dict) -> dict:
        if record.get("name") in (None, "", "Hotel"):
            # A new hotel keeps the name it was started with.
            record["name"] = os.environ.get("HOTEL_NAME") or NAME
        record["name"] = clip(str(record["name"]), 48)
        return super().fresh(record)

    def identity(self) -> dict:
        shown = super().identity()
        if os.environ.get("HOTEL_NAME"):
            shown["name"] = clip(os.environ["HOTEL_NAME"], 48)
        return shown

    def rename(self, name: str) -> dict:
        renamed = clip(name, 48)
        if not renamed:
            return self.identity()
        os.environ.pop("HOTEL_NAME", None)
        return self.keep(name=renamed)

    def status(self) -> dict:
        """Seats taken, floors, and whether apps can sign in."""
        from kinds.hotel.http import STORE

        shown = STORE.snapshot()
        return {"seated": sum(1 for guest in shown.get("guests") or [] if not guest.get("waiting")),
                "floors": len(shown.get("floors") or []),
                "sign_in": not signin.why_cannot(self)}

    def opened(self, port: int):
        from kinds.hotel.http import Handler

        print(f"Keeper key: {self.identity()['keeper']}", flush=True)
        print(f"Kept in: {data.folder()}", flush=True)
        return Handler


def lobby_name(hotel: str) -> str:
    return clip(f"{hotel} Lobby", 48)


def penthouse() -> bool:
    """A top floor that is one locked room, the keeper's own."""
    return os.environ.get("HOTEL_PENTHOUSE", "").strip().lower() in ("1", "true", "yes", "on")


def named_rooms() -> dict[str, dict]:
    """The rooms colony.toml names. A hotel does not start over a list it cannot read."""
    try:
        return rooms.read(os.environ.get("HOTEL_ROOMS", ""))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


def timed_walk() -> bool:
    """Walking takes the plan's seconds. Off: agents and the web page go at once. For a space people see drawn."""
    return os.environ.get("HOTEL_TIMED_WALK", "").strip().lower() in ("1", "true", "yes", "on")


HOTEL = Hotel()
