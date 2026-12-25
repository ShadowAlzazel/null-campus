"""Rooms as nodes, edges with the seconds it takes to walk them. Any building is a new graph file."""

from __future__ import annotations

import heapq
import json
from pathlib import Path

from engine.words import slugify

# A room the graph file does not name still gets walked to: up the stairs, then along the hall.
LOBBY_TO_STAIRS = 15
STAIRS_SECONDS = 25
HALL_SECONDS = 20

ON = {"stairs": "on the stairs", "hall": "in the hall", "door": "at a door"}


def load(plan: Path, kept: Path | None = None) -> dict:
    """The keeper's own graph.json beside the kept files, or the building's plan."""
    chosen = kept if kept and kept.exists() else plan
    return json.loads(chosen.read_text(encoding="utf-8"))


class Graph:
    """The plan from the file, joined to the rooms the hotel holds now.

    rooms: (room id, name, slug, floor level, is lobby) for every room in the store.
    """

    def __init__(self, plan: dict, rooms: list[tuple[str, str, str, int, bool]]):
        self.nodes: dict[str, dict] = {}
        self.links: dict[str, list[tuple[str, int, str]]] = {}
        self.node_of: dict[str, str] = {}
        for node in plan.get("rooms", []):
            self.nodes[node["id"]] = {"name": node.get("name", node["id"]), "floor": int(node.get("floor") or 1),
                                      "kind": node.get("kind", "edge"), "room": None}
        for edge in plan.get("edges", []):
            self.link(edge["from"], edge["to"], int(edge["seconds"]), edge.get("kind", "hall"), edge.get("one_way", False))
        for room_id, name, slug, level, lobby in sorted(rooms, key=lambda room: not room[4]):
            self.place(room_id, name, slug, level, lobby)

    def link(self, start: str, end: str, seconds: int, kind: str, one_way: bool = False) -> None:
        self.links.setdefault(start, []).append((end, seconds, kind))
        if not one_way:
            self.links.setdefault(end, []).append((start, seconds, kind))

    def place(self, room_id: str, name: str, slug: str, level: int, lobby: bool) -> None:
        node_id = "lobby" if lobby else self._named(slug) or f"room-{room_id}"
        if node_id not in self.nodes:
            self.nodes[node_id] = {"name": name, "floor": level, "kind": "centre" if lobby else "edge", "room": None}
            if not lobby:
                self.link(self.landing(level), node_id, HALL_SECONDS, "hall")
        self.nodes[node_id]["room"] = room_id
        self.nodes[node_id]["name"] = name
        self.node_of[room_id] = node_id

    def _named(self, slug: str) -> str:
        for node_id, node in self.nodes.items():
            if node["room"] is None and node["kind"] != "stairs" and slug in (node_id, slugify(node["name"])):
                return node_id
        return ""

    def landing(self, level: int) -> str:
        node_id = f"stairs-{level}"
        if node_id not in self.nodes:
            self.nodes[node_id] = {"name": f"the floor {level} landing", "floor": level, "kind": "stairs", "room": None}
            if level <= 1:
                self.link("lobby", node_id, LOBBY_TO_STAIRS, "hall")
            else:
                self.link(self.landing(level - 1), node_id, STAIRS_SECONDS, "stairs")
        return node_id

    def _reach(self, start: str) -> tuple[dict[str, int], dict[str, tuple[str, int, str]]]:
        best, came = {start: 0}, {}
        queue = [(0, start)]
        while queue:
            spent, node = heapq.heappop(queue)
            if spent > best[node]:
                continue
            for other, seconds, kind in self.links.get(node, []):
                if spent + seconds < best.get(other, float("inf")):
                    best[other] = spent + seconds
                    came[other] = (node, seconds, kind)
                    heapq.heappush(queue, (spent + seconds, other))
        return best, came

    def route(self, start: str, goal: str) -> list[list]:
        """The shortest walk as legs: [from, to, seconds, kind]."""
        best, came = self._reach(start)
        if goal not in best:
            raise ValueError("No way there.")
        legs, node = [], goal
        while node != start:
            back, seconds, kind = came[node]
            legs.append([back, node, seconds, kind])
            node = back
        return legs[::-1]

    def distances(self, start: str) -> dict[str, int]:
        """Seconds from start to every room it can reach, by room id."""
        best, _came = self._reach(start)
        return {room_id: best[node] for room_id, node in self.node_of.items() if node in best}
