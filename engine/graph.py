"""The plan as a graph: rooms and landings as nodes, paths with the seconds it takes to walk them."""

from __future__ import annotations

import heapq

ON = {"stairs": "on the stairs", "hall": "in the hall"}


class Graph:
    """plan is what layout.plan gives. The first room is the entrance."""

    def __init__(self, plan: dict):
        self.entrance = plan["rooms"][0]["id"]
        self.links: dict[str, list[tuple[str, int, str]]] = {node["id"]: [] for node in plan["rooms"]}
        for path in plan["paths"]:
            self.links[path["from"]].append((path["to"], path["seconds"], path["kind"]))
            self.links[path["to"]].append((path["from"], path["seconds"], path["kind"]))

    def _reach(self, start: str) -> tuple[dict[str, int], dict[str, tuple[str, int, str]]]:
        best, came = {start: 0}, {}
        queue = [(0, start)]
        while queue:
            spent, node = heapq.heappop(queue)
            if spent > best[node]:
                continue
            for other, seconds, kind in self.links[node]:
                if spent + seconds < best.get(other, float("inf")):
                    best[other] = spent + seconds
                    came[other] = (node, seconds, kind)
                    heapq.heappush(queue, (spent + seconds, other))
        return best, came

    def route(self, start: str, goal: str) -> list[list]:
        """The shortest walk as legs: [from, to, seconds, kind]. From a room that is gone, it starts at the entrance."""
        start = start if start in self.links else self.entrance
        _best, came = self._reach(start)
        legs, node = [], goal
        while node != start:
            back, seconds, kind = came[node]
            legs.append([back, node, seconds, kind])
            node = back
        return legs[::-1]

    def distances(self, start: str) -> dict[str, int]:
        """Seconds from start to every room and landing."""
        return self._reach(start)[0]
