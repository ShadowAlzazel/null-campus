"""One guest's walk along the graph: setting off, how far along they are, and when it is over.

A walk is {to, name, legs, started}. Each leg is [from, to, seconds, kind], as graph.route gives it.
"""

from __future__ import annotations

from engine.graph import ON, Graph


def set_off(graph: Graph, start: str, goal: str, moment: float, current: dict | None = None) -> tuple[list[list], float]:
    """The legs to walk, and when the first began. Someone already walking finishes the edge they are on, then turns."""
    if not current:
        return graph.route(start, goal), moment
    index, into = progress(current, moment)
    leg = current["legs"][index]
    return [leg, *graph.route(leg[1], goal)], moment - into


def progress(walk: dict, moment: float) -> tuple[int, float]:
    """Which leg of a walk a guest is on, and how many seconds into it."""
    spent = max(0.0, moment - walk["started"])
    for index, leg in enumerate(walk["legs"]):
        if spent < leg[2] or index == len(walk["legs"]) - 1:
            return index, min(spent, leg[2])
        spent -= leg[2]
    return 0, 0.0


def total(walk: dict) -> int:
    return sum(leg[2] for leg in walk["legs"])


def is_over(walk: dict, moment: float) -> bool:
    return walk["started"] + total(walk) <= moment


def shown(walk: dict, room_name: str, moment: float) -> dict:
    """What a guest is told of their walk."""
    index, _into = progress(walk, moment)
    return {
        "to": room_name,
        "to_id": walk["to"],
        "seconds": max(1, round(total(walk) - (moment - walk["started"]))),
        "total": total(walk),
        "on": ON.get(walk["legs"][index][3], "on the way"),
    }
