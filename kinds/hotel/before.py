"""The hotel's old tool names, answered but not listed, until agents have moved over to the six."""

from __future__ import annotations

ROOM = {"room", "who", "colony.who", "catch_up", "lobby"}
SHEETS = {"board": "board", "colony.note": "board", "handoff": "handoff", "colony.handoff": "handoff"}


def renamed(tool, given: dict) -> tuple:
    """An old call as one of the six. A name that is not old stays as it is."""
    if not isinstance(tool, str):
        return tool, given
    kept = {"id": given["id"]} if given.get("id") else {}
    if tool in ROOM:
        return "look", kept
    if tool == "floors":
        return "look", {"at": "rooms", **kept}
    if tool == "chat":
        return ("say", given) if given.get("body") else ("look", {"at": "chat", **kept})
    if tool in SHEETS:
        sheet = SHEETS[tool]
        if sheet == "board":
            given = {key: value for key, value in given.items() if key != "title"}
        elif given.get("title") or given.get("body"):
            given = {**given, "title": given.get("title") or ""}
        return ("write", given) if any(given.get(word) for word in ("body", "title", "remove")) else ("look", {"at": sheet, **kept})
    return tool, given
