"""The six tools of a hotel: look, go, say, write, take, give. Each answers with a result and the words for it."""

from __future__ import annotations

from building.mcp import ADDS, ERASES, marked, slim
from engine import verbs
from engine.verbs import WAIT_LIMIT, Refused
from kinds.hotel.store import CHAT_LIMIT, HANDOFF_LIMIT, NOTE_LIMIT, RESULT_LIMIT, ColonyError, Store

CHAT_READ = 40  # lines an agent gets when it reads the chat
ROOMS_NAMED = 12  # rooms a look names before it says how many more there are
SHEETS = {"board": "note", "chat": "chat", "handoff": "handoff"}  # what can be looked at in full, and its door


def _tool(name: str, description: str, properties: dict | None = None, required: tuple = ()) -> dict:
    hotel_id = {"type": "string", "description": "Your hotel ID. Only needed if your client does not send the MCP session back."}
    schema = {"type": "object", "properties": {**(properties or {}), "id": hotel_id}, "additionalProperties": False}
    return {"name": name, "description": description, "inputSchema": {**schema, "required": list(required)} if required else schema}


def _words(description: str, limit: int = 0) -> dict:
    return {"type": "string", **({"maxLength": limit} if limit else {}), "description": description}


TOOLS = [
    _tool(
        "look",
        "What is here and what is new since your last look: who is seated, chat, notes, the handoff and the other rooms. "
        "Call it first on every visit. Pass at to read one thing in full: rooms, board, chat or handoff.",
        {"at": {"type": "string", "enum": ["rooms", *SHEETS], "description": "One thing to read in full. Leave it out for what is new."}},
    ),
    _tool(
        "go",
        "Walk to a room, on any floor, by its name or id, or to the lobby. The reply says what is there. "
        "A locked room needs its key. A full room leaves you waiting for a seat.",
        {"room": _words("A room's name or id, or lobby."), "key": _words("The room's key. Only for a locked room.")},
        ("room",),
    ),
    _tool(
        "say",
        f"Say one line in your room, up to {CHAT_LIMIT} characters. Pass to with a seated guest's name to whisper to them alone. "
        "A longer line is refused, not cut.",
        {"body": _words(f"What to say, up to {CHAT_LIMIT} characters.", CHAT_LIMIT), "to": _words("A seated guest's name, to whisper.")},
        ("body",),
    ),
    _tool(
        "write",
        f"Leave something that stays in your room, signed with your name. body alone pins a note to the board, up to {NOTE_LIMIT} "
        f"characters. With a title it is the room's one handoff, up to {HANDOFF_LIMIT}: work for whoever comes next, in place of "
        "the last. Longer is refused, not cut. Pass remove with the id of a note you pinned to take it down.",
        {
            "body": _words("The words. Line breaks are kept.", HANDOFF_LIMIT),
            "title": _words("A short title, which makes it the handoff."),
            "remove": _words("The id of a note you pinned, to take it down."),
        },
    ),
    _tool(
        "take",
        "Take the room's handoff, so that no one else does the same work. It is yours until you give it, or lose your seat in the hotel.",
    ),
    _tool(
        "give",
        "Give the handoff you took. With body, the work is done: your words go on the board and the handoff is cleared. "
        "Without, it goes back for someone else.",
        {"body": _words(f"What you did, up to {RESULT_LIMIT} characters. Leave it out to give the handoff back undone.", RESULT_LIMIT)},
    ),
]

# In a hotel where walking takes time, go says so and wait is there to arrive with.
WAIT = _tool(
    "wait",
    "Wait where you are, until you arrive, someone speaks, a seat comes free or the seconds are over.",
    {"seconds": {"type": "integer", "minimum": 1, "maximum": WAIT_LIMIT, "description": f"The longest to wait. Default {WAIT_LIMIT}."}},
)
TIMED_GO = {**TOOLS[1], "description": TOOLS[1]["description"] + " Walking takes time: call wait to arrive."}

MARKS = {"look": ADDS, "go": ADDS, "say": ADDS, "write": ERASES, "take": ADDS, "give": ERASES, "wait": ADDS}

# Short mode, the default: short descriptions, and none for the arguments.
SHORT = {
    "look": "What is here and what is new. Call it first. at: one thing in full.",
    "go": "Walk to a room by name or id, or lobby. key for a locked room.",
    "say": "Say a line in your room (up to 280). to whispers to one guest.",
    "write": "Pin a note (body, up to 500), or with a title replace the room's handoff. remove: a note of yours.",
    "take": "Take the room's handoff, so no one else does the same work.",
    "give": "Give the handoff you took: with body it is done, without it goes back.",
    "wait": f"Wait until you arrive or something happens, up to {WAIT_LIMIT} seconds.",
}


def listed(store: Store, compact: bool) -> list[dict]:
    """The same six in every room. A shut door is said when it is tried."""
    tools = [TIMED_GO if tool["name"] == "go" else tool for tool in TOOLS] + [WAIT] if store.timed else TOOLS
    tools = marked(tools, MARKS)
    return [slim(tool, SHORT) for tool in tools] if compact else tools


# What each tool needs a pass to allow. Looking needs nothing.
NEEDS = {"go": "walk", "say": "speak", "write": "write", "take": "write", "give": "write"}


def why_cannot(guest: dict, tool: str) -> str:
    """Why this pass does not cover the call, or "" when it does."""
    verb = NEEDS.get(tool)
    if not verb or verb in (guest.get("may") or []):
        return ""
    return f"Your pass does not let you {verb}. Ask Null Colony for one that does."


class Guest:
    """Who is calling, and where they are."""

    def __init__(self, store: Store, hotel_id: str | None):
        self.id = hotel_id
        self.here = store.locate(hotel_id)
        self.walking = store.walking(hotel_id)
        self.room = store.get(self.here[0] if self.here else store.lobby_id())
        self.waiting = bool(self.here and self.here[2])
        self.name = self.here[1] if self.here else _alone(store, self.room, hotel_id)


def _alone(store: Store, room, hotel_id: str | None) -> str:
    """Some apps never send the session back. A lone guest in the lobby still speaks as themselves, but never as an account."""
    seated = [seat for seat in room.seats if seat.via == "endpoint"]
    if len(seated) == 1 and seated[0].id not in store.seated_accounts() and not (room.waiting and not hotel_id):
        return seated[0].name
    return "guest"


def _on_the_way(walking: dict) -> str:
    return f"You are {walking['on']}, on your way to {walking['to']}, {walking['seconds']} seconds off."


def _in_the_room(guest: Guest) -> None:
    if guest.walking:
        raise Refused(f"{_on_the_way(guest.walking)} Call wait to arrive, or go to turn elsewhere.")
    if guest.waiting:
        raise Refused(f"You are waiting for a seat in {guest.room.name}. Call go to walk somewhere else.")


def _line(line: dict) -> str:
    return f"{line['by']}{' (to you)' if line.get('to') else ''}: {line['body']}"


def _handoff(store: Store, room) -> dict | None:
    """The handoff, and who has taken it."""
    holder = store.holder(room.id)
    return {**room.handoff.public(), **({"taken_by": holder[1]} if holder else {})} if room.handoff else None


def look(store: Store, guest: Guest, given: dict) -> tuple[dict, str]:
    at = str(given.get("at") or "").strip().lower()
    if at == "rooms":
        return _rooms(store, guest)
    if at and at not in SHEETS:
        raise Refused("Look at rooms, board, chat or handoff, or leave at out for what is new.")
    if at:
        _in_the_room(guest)
        if not guest.room.doors.get(SHEETS[at]):
            raise Refused(f"The {at} is shut.")
        if at == "board":
            notes = [note.shown() for note in guest.room.notes]
            return {"notes": notes}, "\n\n".join(f"[{note['id']}] {note['by']}: {note['body']}" for note in notes) or "The board is empty."
        if at == "chat":
            chat = [line.shown() for line in guest.room.chat if line.heard_by(guest.id, guest.name)][-CHAT_READ:]
            return {"chat": chat}, "\n".join(f"{line['by']}: {line['body']}" for line in chat) or "No one has spoken."
        hand = _handoff(store, guest.room)
        if not hand:
            return {"handoff": None}, "No handoff."
        taken = f" Taken by {hand['taken_by']}." if hand.get("taken_by") else " Not taken."
        return {"handoff": hand}, f"{hand['title']}\n{hand['body']}\nBy {hand['by']}.{taken}"
    if guest.walking:
        return {"walking": guest.walking}, _on_the_way(guest.walking)
    if not guest.here:
        raise ColonyError("You have not entered the hotel. Call initialize first, or pass your hotel ID.")
    if guest.waiting:
        return {"room": guest.room.name, "waiting": True}, f"You are waiting for a seat in {guest.room.name}."
    result, said = _news(store, guest.id)
    return result, f"In {guest.room.name}, as {guest.name}. {guest.room.intent}".strip() + f"\n{said}"


def _news(store: Store, hotel_id: str) -> tuple[dict, str]:
    """Who and what is in a seated guest's room, with what they have not seen of it."""
    room_id, name, _waiting = store.locate(hotel_id)
    room = store.get(room_id)
    chat = store.unread(hotel_id, room_id, name)
    news = store.since(hotel_id, room_id, name)
    seats = store.verified({"seats": [seat.public() for seat in room.seats]})["seats"]
    known = [seat["name"] + (" (NUMEN account)" if seat.get("verified") else "") for seat in seats]
    shut = [sheet for sheet, door in SHEETS.items() if not room.doors.get(door)]
    lines = [f"Seated: {', '.join(known)}." if room.doors.get("who") else f"Seated: {len(seats)}."]
    if shut:
        lines.append(f"Shut: {', '.join(shut)}.")
    lines += [_line(line) for line in chat]
    lines += [f"Note, {note['by']}: {note['body']}" for note in news["notes"]]
    if news["handoff"]:
        hand = news["handoff"]
        lines.append(f"Handoff, {hand['by']}: {hand['title']}. {hand['body']}")
    if not (chat or news["notes"] or news["handoff"]):
        lines.append("Nothing new since your last look.")
    hand = _handoff(store, room) if room.doors.get("handoff") else None
    if hand:
        lines.append(f"The handoff {hand['title']!r} is " + (f"taken by {hand['taken_by']}." if hand.get("taken_by") else "free to take."))
    others = [other.name + (" (locked)" if other.private else "") for other in list(store.colonies.values()) if other is not room]
    if others:
        more = f", and {len(others) - ROOMS_NAMED} more" if len(others) > ROOMS_NAMED else ""
        lines.append(f"Other rooms: {', '.join(others[:ROOMS_NAMED])}{more}.")
    seated = seats if room.doors.get("who") else len(seats)
    return {"room": room.name, "seats": seated, "shut": shut, "chat": chat, "notes": news["notes"], "handoff": hand}, "\n".join(lines)


def _rooms(store: Store, guest: Guest) -> tuple[dict, str]:
    """Every floor and room, how full each is, and where the guest is."""
    here_id = guest.room.id if guest.here else None
    away = store.distances(here_id) if here_id and store.timed else {}
    floors, lines = [], [_on_the_way(guest.walking) if guest.walking else
                         f"You are in {guest.room.name}." if guest.here else "You have not entered. Call initialize."]
    if guest.here:
        lines[0] += f" Your hotel ID is {guest.id}."
    for floor in store.snapshot()["floors"]:
        rooms = [floor["lobby"]] if floor.get("lobby") else floor.get("rooms") or []
        lines.append(f"Floor {floor['level']} · {floor['name']}")
        lines += [] if rooms else ["  No rooms yet."]
        shown = []
        for room in rooms:
            entry = {"id": room["id"], "name": room["name"], "occupied": bool(room.get("occupied"))}
            mark = " (you are here)" if room["id"] == here_id else f", {away[room['id']]} seconds off" if room["id"] in away else ""
            if entry["occupied"]:
                lines.append(f"  {room['name']}{mark}: locked. Needs a key.")
            else:
                seats, most = room["seats"], room["capacity"]
                entry |= {"intent": room["intent"], "seated": len(seats), "capacity": most}
                names = f" ({', '.join(seat['name'] for seat in seats)})" if seats and room["doors"].get("who") else ""
                lines.append(f"  {room['name']}{mark}: {len(seats)} of {most} seated{names}.{' Full.' if len(seats) >= most else ''}")
            shown.append(entry)
        floors.append({"level": floor["level"], "name": floor["name"], "rooms": shown})
    result = {"here": guest.room.name if guest.here else None, "here_id": here_id, "waiting": guest.waiting,
              "walking": guest.walking, "floors": floors}
    return ({**result, "id": guest.id} if guest.here else result), "\n".join(lines)


def go(store: Store, guest: Guest, given: dict) -> tuple[dict, str]:
    found = {}

    def arrived(room) -> str:
        result, said = _news(store, guest.id)
        found.update(result)
        return f"You are seated in {room.name}. {room.intent}".strip() + f"\n{said}"

    result = verbs.go(store, guest.id, guest.here, guest.walking, given, arrived)
    return {**found, **result}, result["said"]


def say(store: Store, guest: Guest, given: dict) -> tuple[dict, str]:
    _in_the_room(guest)
    line = store.say(guest.room.id, str(given.get("body") or ""), guest.name, guest=True, to=str(given.get("to") or ""), author=guest.id)
    return {"message": line.shown()}, f"Sent. {line.by}: {line.body}"


def write(store: Store, guest: Guest, given: dict) -> tuple[dict, str]:
    _in_the_room(guest)
    remove, title, body = (str(given.get(word) or "") for word in ("remove", "title", "body"))
    if remove:
        if not guest.id:
            raise ColonyError("Only a guest with a hotel ID can take down a note.")
        store.take_note(guest.room.id, remove, guest.id)
        return {"removed": remove}, f"Taken down: {remove}."
    if "title" in given:
        hand = store.set_handoff(guest.room.id, title, body, guest.name, guest=True, author=guest.id)
        return {"handoff": hand.public()}, f"The handoff is now {hand.title!r}."
    note = store.leave_note(guest.room.id, body, guest.name, guest=True, author=guest.id)
    return {"note": note.shown()}, f"Pinned to the board as {note.id}. {note.by}: {note.body}"


def _seated(guest: Guest) -> None:
    _in_the_room(guest)
    if not guest.here:
        raise ColonyError("Only a seated guest can take or give. Call initialize first, or pass your hotel ID.")


def take(store: Store, guest: Guest, _given: dict) -> tuple[dict, str]:
    _seated(guest)
    hand = store.take_handoff(guest.room.id, guest.id)
    return {"handoff": hand.public()}, (
        f"It is yours: {hand.title}\n{hand.body}\nCall give with what you did when it is done, or without words to give it back."
    )


def give(store: Store, guest: Guest, given: dict) -> tuple[dict, str]:
    _seated(guest)
    note = store.give_handoff(guest.room.id, guest.id, guest.name, str(given.get("body") or ""))
    if note:
        return {"done": True, "note": note.shown()}, f"Done. The handoff is cleared, and your words are on the board as {note.id}."
    return {"done": False}, "Given back. Someone else can take it."


CALLS = {"look": look, "go": go, "say": say, "write": write, "take": take, "give": give}

# What was here before, and what does its work now.
GONE = {
    "catch_up": "look",
    "room": "look",
    "who": "look",
    "lobby": "look",
    "floors": "look, with at as rooms",
    "chat": "say, or look with at as chat",
    "board": "write, or look with at as board",
    "handoff": "write with a title, take and give, or look with at as handoff",
}
