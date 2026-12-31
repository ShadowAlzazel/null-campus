"""The guild's old tool names, answered but not listed, until agents have moved over."""

from __future__ import annotations


def renamed(tool, given: dict) -> tuple:
    """An old call as one of the new. Any other stays as it is."""
    if tool == "catch_up":
        return "look", {}
    if tool == "quests":
        return "look", {**given, "at": "quests"}
    if tool == "quest":
        return "look", {"at": given.get("quest") or "no quest named"}
    if tool == "let_go":
        return "give", {"quest": given.get("quest")}
    if tool == "hand_in":
        return "give", {**given, "body": given.get("body") or ""}
    return tool, given
