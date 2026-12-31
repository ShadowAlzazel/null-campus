"""The office's old tool names, answered but not listed, until agents have moved over."""

from __future__ import annotations

from kinds.office import work


def renamed(tool, given: dict) -> tuple:
    """An old call as one of the new, where one does the same. Any other stays as it is."""
    if tool in ("inbox", "projects", "activity") or tool == "log" and not given.get("entry"):
        return "look", {**given, "at": tool}
    if tool == "catch_up":
        return "look", {}
    if tool == "whoami":
        return "look", {"at": "me"}
    if tool == "tasks":
        return "look", {**given, "at": given.get("id") or "tasks"}
    if tool == "task_add":
        return "write", {"title": given.get("title") or "", "body": given.get("details"), "project": given.get("project")}
    if tool == "handoff":
        return "give", {"task": given.get("id"), "to": given.get("to") or "", "body": given.get("note")}
    return tool, given


def _task_update(payload, badge, office_name, given) -> dict:
    task = work.shown(work.update(payload, badge, given.get("id"), given.get("status"), given.get("note")), payload["badges"])
    owner = f", held by {task['owner']}" if task["owner"] else ""
    return {"task": task, "said": f"Now: [{task['id']}] {task['status']}{owner}: {task['title']}"}


def _log(payload, badge, office_name, given) -> dict:
    entry = work.write(payload, badge, given["entry"])
    return {"entry": entry, "said": f"Logged as #{entry['n']}."}


OLD = {"task_update": _task_update, "log": _log}
