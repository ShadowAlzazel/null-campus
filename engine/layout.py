"""Where every room stands, worked out from its floor and the room it is near. Nobody draws a map.

Same rooms in the same order, same plan; a room added last moves no other. x and y count blocks, and the
stairwell stands over the entrance on every floor.
"""

from __future__ import annotations

from typing import Iterator

ROOM, HALL = 4, 2  # blocks: a room is 4 by 4, with halls 2 wide between rooms
FLIGHT = 12  # seconds for one flight of stairs; a hall takes a second a block
STEP = ROOM + HALL
Cell = tuple[int, int]


def _around(x: int, y: int) -> Iterator[Cell]:
    """Cells around this one, nearest first."""
    far = 0
    while True:
        ring = [(x + a, y + b) for a in range(-far, far + 1) for b in {abs(a) - far, far - abs(a)}]
        yield from sorted(ring, key=lambda cell: (cell[1], cell[0]))
        far += 1


def plan(rooms: list[dict]) -> dict:
    """rooms: [{id, name, floor, near}], the entrance first and alone on floor 1. near is a room's id, or nothing."""
    known = {room["id"]: room for room in rooms}
    entrance = rooms[0]["id"]
    top = max(room["floor"] for room in rooms)
    stairs = {level: entrance if level == 1 else f"stairs-{level}" for level in range(1, top + 1)}
    at: dict[str, Cell] = {entrance: (0, 0)}
    taken = {(level, (0, 0)) for level in stairs}
    paths = [{"from": stairs[level - 1], "to": stairs[level], "kind": "stairs", "seconds": FLIGHT} for level in range(2, top + 1)]
    for room in rooms:
        # The room it is near stands first, and the one that is near, until one stands or they lead round in a circle.
        line: list[dict] = []
        while room and room["id"] not in at and room not in line:
            line.append(room)
            room = known.get(room.get("near"))
        for room in reversed(line):
            near, level = room.get("near"), room["floor"]
            cell = next(cell for cell in _around(*at.get(near, (0, 0))) if (level, cell) not in taken)
            at[room["id"]] = cell
            taken.add((level, cell))
            beside = near if near in at and near != room["id"] and known[near]["floor"] == level else stairs[level]
            far = STEP * (abs(cell[0] - at.get(beside, (0, 0))[0]) + abs(cell[1] - at.get(beside, (0, 0))[1]))
            paths.append({"from": beside, "to": room["id"], "kind": "hall", "seconds": far})
    shown = [{"id": room["id"], "name": room["name"], "kind": "lobby" if room["id"] == entrance else "room", "floor": room["floor"],
              "x": at[room["id"]][0] * STEP, "y": at[room["id"]][1] * STEP} for room in rooms]
    shown += [{"id": stairs[level], "name": f"the floor {level} landing", "kind": "stairs", "floor": level, "x": 0, "y": 0}
              for level in range(2, top + 1)]
    return {"blocks": {"room": ROOM, "hall": HALL}, "rooms": shown, "paths": paths}
