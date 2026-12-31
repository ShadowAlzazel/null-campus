"""The rooms colony.toml names: [hotel.rooms.<slug>], each with only what it wants to say. Read, checked, and nothing else."""

from __future__ import annotations

import json

from engine.words import clip, slugify

SETTINGS = {"name": str, "about": str, "floor": int, "near": str, "seats": int, "locked": bool}
HIGHEST = 99


def why_cannot(slug: str, room, rooms: dict) -> str:
    """Why this room cannot stand as written, or "" when it can."""
    if slug == "lobby":
        return "the lobby is always there. It takes the hotel's name"
    if slugify(slug) != slug:
        return f"write its table's name as [hotel.rooms.{slugify(slug)}], and the name guests see as name"
    if not isinstance(room, dict):
        return f"write it as a table, [hotel.rooms.{slug}]"
    for key, value in room.items():
        if key not in SETTINGS:
            return f"{key} is not a setting of a room. Known: {', '.join(SETTINGS)}"
        if type(value) is not SETTINGS[key]:
            return f"{key} is not written right"
    if not 2 <= room.get("floor", 2) <= HIGHEST:
        return f"floor goes from 2 to {HIGHEST}. The lobby is the first floor"
    if "name" in room and not clip(room["name"], 48):
        return "name is empty"
    if room.get("near", "lobby") not in ("lobby", *rooms):
        return f"it is near {room['near']}, which is not a room in this file"
    seen, near = {slug}, room.get("near")
    while near in rooms and isinstance(rooms[near], dict):
        if near in seen:
            return "the rooms it is near lead round in a circle. One of them must be near the lobby"
        seen.add(near)
        near = rooms[near].get("near")
    return ""


def read(text: str) -> dict[str, dict]:
    """HOTEL_ROOMS, as building/config.py writes it from colony.toml. ValueError says what to fix."""
    if not text.strip():
        return {}
    try:
        rooms = json.loads(text)
    except ValueError as exc:
        raise ValueError("HOTEL_ROOMS is not JSON.") from exc
    if not isinstance(rooms, dict):
        raise ValueError("HOTEL_ROOMS is not a table of rooms.")
    for slug, room in rooms.items():
        if why := why_cannot(slug, room, rooms):
            raise ValueError(f"Room {slug} in colony.toml: {why}.")
    return rooms
