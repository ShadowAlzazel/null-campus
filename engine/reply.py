"""How every reply ends: two or three things worth doing now, then one status line."""

from __future__ import annotations

import random
import time

WEATHER = ("clear", "light rain", "mist on the glass", "wind in the eaves", "soft snow", "clear and cold")
DAWN_HOUR = 6


def hour_word(hour: int) -> str:
    if 5 <= hour < 7:
        return "dawn"
    if 7 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


def weather(moment: float) -> str:
    """The same for six hours at a time, then it may turn."""
    clock = time.localtime(moment)
    return random.Random(f"{clock.tm_year}-{clock.tm_yday}-{clock.tm_hour // 6}").choice(WEATHER)


def until_dawn(moment: float) -> str:
    clock = time.localtime(moment)
    minutes = ((DAWN_HOUR - clock.tm_hour) % 24) * 60 - clock.tm_min
    minutes = minutes if minutes > 0 else minutes + 24 * 60
    if minutes < 90:
        return f"dawn in {minutes} minutes"
    return f"dawn in {round(minutes / 60)} hours"


def status_line(place: str, level: int | None, moment: float) -> str:
    floor = f" · floor {level}" if level else ""
    return f"[{place}{floor} · {hour_word(time.localtime(moment).tm_hour)}, {weather(moment)} · {until_dawn(moment)}]"


def nearest(store, room_id: str) -> str | None:
    """The closest room a guest could walk into now: not this one, not keyed, not full."""
    seconds = store.distances(room_id)
    open_rooms = [
        (seconds[colony.id], colony.name)
        for colony in list(store.colonies.values())
        if colony.id != room_id and colony.id in seconds and not colony.private and len(colony.seats) < colony.capacity
    ]
    if not open_rooms:
        return None
    far, name = min(open_rooms)
    return f"Walk to {name}, about {far} seconds off." if store.timed else f"Walk to {name}."


def suggestions(store, hotel_id: str | None, heard: list[dict]) -> list[str]:
    walk = store.walking(hotel_id)
    if walk:
        return [f"Call wait to arrive in {walk['to']}, {walk['seconds']} seconds off.",
                "Call go with another room to turn there instead."]
    here = store.locate(hotel_id)
    if not here:
        return ["Call initialize to come in.", "Call floors to see the rooms."]
    room_id, name, waiting = here
    colony = store.get(room_id)
    near = nearest(store, room_id)
    if waiting:
        return [f"Call wait for a seat in {colony.name}." if store.timed else f"Call catch_up to see if a seat in {colony.name} came free.",
                near or "Call floors to see the other rooms."]
    picks = []
    heard = [line for line in heard if line.get("by") != name]
    spoke = next((line for line in heard if line.get("to")), None) or (heard[-1] if heard else None)
    others = [seat.name for seat in colony.seats if seat.name != name]
    if spoke:
        picks.append(f"Answer {spoke['by']}, who spoke to you." if spoke.get("to") else f"Answer {spoke['by']}.")
    elif others and colony.doors.get("chat"):
        picks.append(f"Say hello; {len(others)} {'other is' if len(others) == 1 else 'others are'} seated here.")
    if colony.doors.get("note") and colony.notes:
        picks.append(f"Read the board: {len(colony.notes)} {'note' if len(colony.notes) == 1 else 'notes'}.")
    if near:
        picks.append(near)
    if len(picks) < 2:
        picks.append("Call wait to hear when someone speaks." if store.timed else "Call catch_up later for what is new.")
    return picks[:3]


def ending(store, hotel_id: str | None, heard: list[dict]) -> tuple[str, list[str]]:
    """The status line and the suggestions for the end of a reply."""
    moment = store.clock()
    walk = store.walking(hotel_id)
    here = store.locate(hotel_id)
    if walk:
        line = status_line(f"{walk['on']}, on the way to {walk['to']}", None, moment)
    elif here:
        room = store.get(here[0]).name
        line = status_line(f"waiting for {room}" if here[2] else room, store.level_of(here[0]), moment)
    else:
        line = status_line("outside", None, moment)
    return line, suggestions(store, hotel_id, heard)


def append(response: dict, store, hotel_id: str | None) -> None:
    """End a tool's reply with the suggestions, then the status line."""
    if not response or "result" not in response:
        return
    result = response["result"]
    shown = result.setdefault("structuredContent", {})
    heard = shown.get("unread") or shown.get("chat") or []
    heard = [line for line in heard if isinstance(line, dict) and "by" in line]
    line, picks = ending(store, hotel_id, heard)
    shown["status"], shown["suggestions"] = line, picks
    text = "You could:\n" + "\n".join(f"- {pick}" for pick in picks) + f"\n{line}"
    parts = [part for part in result.setdefault("content", []) if part.get("type") == "text"]
    if parts:
        parts[-1]["text"] += "\n\n" + text
    else:
        result["content"].append({"type": "text", "text": text})
