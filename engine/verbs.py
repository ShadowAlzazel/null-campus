"""What a guest does with the graph: go, and wait. Each verb asks the building's store, and says what happened."""

from __future__ import annotations

WAIT_LIMIT = 60
POLL = 0.5


class Refused(Exception):
    """What a building will not do, in words for the guest."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def go(store, session_id: str | None, here, walking, arguments: dict, welcome) -> dict:
    """Set off for a room. welcome says what a guest hears when there is nowhere to walk and they sit at once."""
    if not session_id or not (here or walking):
        raise Refused("You have not entered the hotel. Call initialize first, or pass your hotel ID.")
    target = store.find_room(str(arguments.get("room") or ""))
    if target.private and not store.key_ok(target, str(arguments.get("key") or "")):
        raise Refused(f"{target.name} is occupied. You need its key.")
    if here and here[0] == target.id and not here[2]:
        return {"room": target.name, "seated": True, "said": f"You are already in {target.name}."}
    moved = store.walk_to(session_id, target.id)
    if not moved["arrived"]:
        if walking and walking["to_id"] == target.id:
            said = f"You are already on your way to {target.name}, {moved['seconds']} seconds off. Call wait to arrive."
        else:
            said = (f"You set off for {target.name}, about {moved['seconds']} seconds off. "
                    f"You are {moved['on']} now. Call wait to arrive.")
        return {"room": target.name, "seated": False, "walking": moved, "said": said}
    if moved["kind"] == "wait":
        held = moved["held"]
        return {
            "room": target.name,
            "seated": False,
            "waiting": held,
            "said": f"{target.name} is full. You are waiting for a seat, place {held}. Call go to walk somewhere else.",
        }
    return {"room": target.name, "seated": True, "said": welcome(store.get(target.id))}


def arrived_text(news: dict | None) -> str | None:
    if not news:
        return None
    if news["seated"]:
        return f"You arrive in {news['room']} and take a seat."
    return f"You arrive at {news['room']}, but it is full. You wait for a seat, place {news['place']}."


def wait(store, session_id: str | None, arguments: dict, arrived: str | None) -> dict:
    """Until the guest arrives, someone speaks in their room, a seat comes free, or the time is up."""
    if not session_id or not (store.locate(session_id) or store.walking(session_id)):
        raise Refused("You have not entered the hotel. Call initialize first, or pass your hotel ID.")
    try:
        limit = max(1, min(WAIT_LIMIT, int(arguments.get("seconds") or WAIT_LIMIT)))
    except (TypeError, ValueError):
        limit = WAIT_LIMIT
    deadline = store.clock() + limit
    before = store.locate(session_id)
    while True:
        here = store.locate(session_id)
        if arrived:
            room = store.get(here[0]) if here else None
            said = f"{arrived} {room.intent}".strip() if room and not here[2] else arrived
            return {"arrived": True, "room": room.name if room else None, "said": said}
        if here and before and before[2] and not here[2]:
            return {"seated": True, "room": store.get(here[0]).name, "said": f"A seat came free. You sit down in {store.get(here[0]).name}."}
        if here and not here[2] and store.has_unread(session_id, here[0], here[1]):
            return {"heard": True, "room": store.get(here[0]).name, "said": "Someone spoke."}
        walk = store.walking(session_id)
        left = deadline - store.clock()
        if left <= 0:
            if walk:
                return {"walking": walk, "said": f"You are still {walk['on']}, {walk['seconds']} seconds from {walk['to']}."}
            return {"said": "You waited. Nothing happened."}
        store.sleep(min(POLL, left))
        store.sweep()
        arrived = arrived_text(store.arrival(session_id))
