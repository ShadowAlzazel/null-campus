"""The office's work: a task board, handoffs, and a log of who did what.

These are rules over the vault's payload, which the office holds open and saves. Every change is
logged. The log is a chain: each entry carries the hash of the one before, so an edited or
missing entry shows.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timezone

TITLE = 120
DETAILS = 2000
NOTE = 1000
ENTRY = 500
MAX_LOG = 2000
ABOUT = 300
MEMORY = 2000
MAX_MEMORY = 200
STATUSES = ("open", "claimed", "blocked", "done")
GENESIS = "0" * 64


class WorkError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def words(value, limit: int, kind: str, required: bool = True) -> str:
    """Text as written, line breaks kept. Too long is refused, never cut."""
    lines = [" ".join(line.split()) for line in str(value or "").replace("\r\n", "\n").split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if required and not text:
        raise WorkError(f"{kind} needs words.")
    if len(text) > limit:
        raise WorkError(f"{kind} holds up to {limit} characters. This one has {len(text)}. Split it, or say less.")
    return text


def ready(payload: dict) -> dict:
    """A vault built before the work existed gets its empty board, inbox, and log."""
    payload.setdefault("tasks", {})
    payload.setdefault("inbox", {})
    payload.setdefault("log", [])
    payload.setdefault("projects", {})
    payload.setdefault("notebooks", {})
    return payload


# Projects. A project's tasks, and everything about them, are seen only by its members.
# To anyone else they are not there at all. Work outside any project is the whole office's.


def can_see(payload: dict, badge: dict | None, task: dict) -> bool:
    """The keeper (no badge) sees everything; an agent sees office-wide work and its own projects'."""
    project = payload["projects"].get(task.get("project") or "")
    return badge is None or project is None or badge["id"] in project["members"]


def member(payload: dict, badge_id: str, project_id: str | None) -> bool:
    project = payload["projects"].get(project_id or "")
    return project is None or badge_id in project["members"]


def project_for(payload: dict, badge: dict | None, query) -> dict | None:
    """A project by id or name, if this badge may use it. None for no project."""
    text = " ".join(str(query or "").split()).lower()
    if not text:
        return None
    for project in payload["projects"].values():
        if text in (project["id"], project["name"].lower()) and (badge is None or badge["id"] in project["members"]):
            return project
    raise WorkError("No project by that name that you are in. Look at projects to see yours.", 404)


def create_project(payload: dict, name, about="", repos="") -> dict:
    name = words(name, 48, "A project name")
    if "\n" in name or any(project["name"].lower() == name.lower() for project in payload["projects"].values()):
        raise WorkError("A project needs a one-line name no other project has.", 409)
    named = sorted({repo.strip() for repo in str(repos or "").replace(",", " ").split() if repo.strip()})
    if not all(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) for repo in named):
        raise WorkError("Name the repositories as owner/name, separated by commas.")
    taken = {repo for project in payload["projects"].values() for repo in project["repos"]}
    if taken & set(named):
        raise WorkError(f"{', '.join(sorted(taken & set(named)))} already belongs to another project.", 409)
    project_id = f"p_{secrets.token_hex(3)}"
    payload["projects"][project_id] = {
        "id": project_id, "name": name, "about": words(about, ABOUT, "A project's about", required=False),
        "repos": named, "members": [], "created": now(),
    }
    record(payload, None, f"opened project {name}")
    return payload["projects"][project_id]


def set_member(payload: dict, project_id: str, badge_id: str, joined: bool) -> dict:
    project = payload["projects"].get(project_id)
    if project is None:
        raise WorkError("No project by that id.", 404)
    held = payload["badges"].get(badge_id)
    if held is None:
        raise WorkError("No badge by that id.", 404)
    if joined and badge_id not in project["members"]:
        project["members"].append(badge_id)
        record(payload, None, f"let {held['name']} into project {project['name']}")
    elif not joined and badge_id in project["members"]:
        project["members"].remove(badge_id)
        record(payload, None, f"took {held['name']} off project {project['name']}")
    return project


def close_project(payload: dict, project_id: str) -> None:
    project = payload["projects"].get(project_id)
    if project is None:
        raise WorkError("No project by that id.", 404)
    if any(task.get("project") == project_id for task in payload["tasks"].values()):
        raise WorkError("That project still has tasks. A project with work in it stays.", 409)
    del payload["projects"][project_id]
    record(payload, None, f"closed project {project['name']}")


def projects(payload: dict, badge: dict | None) -> list[dict]:
    names = _names(payload["badges"])
    out = []
    for project in payload["projects"].values():
        if badge is not None and badge["id"] not in project["members"]:
            continue
        open_tasks = sum(1 for task in payload["tasks"].values() if task.get("project") == project["id"] and task["status"] != "done")
        out.append({
            "id": project["id"], "name": project["name"], "about": project["about"], "repos": list(project["repos"]),
            "members": [names.get(member_id, "?") for member_id in project["members"]], "open": open_tasks,
            **({"member_ids": list(project["members"])} if badge is None else {}),
        })
    return out


def repo_project(payload: dict, repo: str) -> dict | None:
    return next((project for project in payload["projects"].values() if repo in project["repos"]), None)


# Notebooks. Each badge's own memory, read and written by that badge alone.


def remember(payload: dict, badge: dict, body) -> dict:
    book = payload["notebooks"].setdefault(badge["id"], [])
    if len(book) >= MAX_MEMORY:
        raise WorkError(f"Your notebook is full at {MAX_MEMORY} entries. Forget some first.")
    entry = {"id": f"m_{secrets.token_hex(3)}", "at": now(), "body": words(body, MEMORY, "A notebook entry")}
    book.append(entry)
    return entry


def recall(payload: dict, badge: dict, query="") -> list[dict]:
    text = str(query or "").strip().lower()
    book = payload["notebooks"].get(badge["id"], [])
    return [dict(entry) for entry in book if not text or text in entry["body"].lower()]


def forget(payload: dict, badge: dict, entry_id) -> None:
    book = payload["notebooks"].get(badge["id"], [])
    kept = [entry for entry in book if entry["id"] != str(entry_id).strip()]
    if len(kept) == len(book):
        raise WorkError("No entry by that id in your notebook.", 404)
    payload["notebooks"][badge["id"]] = kept


def _seal_entry(entry: dict, prev: str) -> str:
    body = {key: value for key, value in entry.items() if key != "hash"}
    return hashlib.sha256((prev + json.dumps(body, sort_keys=True)).encode("utf-8")).hexdigest()


def record(
    payload: dict,
    badge: dict | None,
    what: str,
    task: str | None = None,
    by: str | None = None,
    source: str | None = None,
    project: str | None = None,
) -> dict:
    """One line in the chain. by names an outsider with no badge; source says where it happened."""
    log = payload["log"]
    prev = log[-1]["hash"] if log else payload.get("log_anchor", GENESIS)
    who = by or (badge["name"] if badge else "keeper")
    entry = {"n": (log[-1]["n"] + 1) if log else 1, "at": now(), "by": who, "what": what, "prev": prev}
    if badge:
        entry["badge"] = badge["id"]
    if task:
        entry["task"] = task
    if source:
        entry["source"] = source
    if project:
        entry["project"] = project
    entry["hash"] = _seal_entry(entry, prev)
    log.append(entry)
    if len(log) > MAX_LOG:
        # The oldest go. The chain is still checked from the first entry kept.
        del log[: len(log) - MAX_LOG]
        payload["log_anchor"] = log[0]["prev"]
    return entry


def verify(payload: dict) -> dict:
    prev = payload.get("log_anchor", GENESIS)
    for index, entry in enumerate(payload["log"]):
        if entry.get("prev") != prev or _seal_entry(entry, prev) != entry.get("hash"):
            return {"ok": False, "entries": len(payload["log"]), "broken_at": entry.get("n", index + 1)}
        prev = entry["hash"]
    return {"ok": True, "entries": len(payload["log"])}


def _names(badges: dict) -> dict:
    return {badge_id: held["name"] for badge_id, held in badges.items()}


def _name(names: dict, who) -> str:
    """A badge's name. An outsider, such as github:login, keeps its own; anything else is the keeper."""
    return names.get(who) or (who if ":" in str(who or "") else "keeper")


def shown(task: dict, badges: dict) -> dict:
    names = _names(badges)
    out = {key: task[key] for key in ("id", "title", "details", "status", "created", "updated")}
    out["by"] = _name(names, task["by"])
    out["owner"] = names.get(task["owner"]) if task.get("owner") else None
    out["notes"] = [{"by": _name(names, note["by"]), "at": note["at"], "body": note["body"]} for note in task["notes"]]
    out["links"] = list(task.get("links", []))
    out["project"] = task.get("project")
    return out


def find(payload: dict, task_id: str, badge: dict | None = None) -> dict:
    """A task this badge may see. One it may not is answered exactly as one that does not exist."""
    task = payload["tasks"].get(str(task_id).strip())
    if task is None or not can_see(payload, badge, task):
        raise WorkError("No task by that id. Look at tasks to see the board.", 404)
    return task


def add(payload: dict, badge: dict, title, details="", project=None) -> dict:
    title = words(title, TITLE, "A task title")
    placed = project_for(payload, badge, project)
    details = words(details, DETAILS, "A task's details", required=False)
    task_id = f"t_{secrets.token_hex(3)}"
    while task_id in payload["tasks"]:
        task_id = f"t_{secrets.token_hex(3)}"
    stamp = now()
    payload["tasks"][task_id] = {
        "id": task_id, "title": title, "details": details, "status": "open", "owner": None,
        "by": badge["id"], "created": stamp, "updated": stamp, "notes": [],
    }
    if placed:
        payload["tasks"][task_id]["project"] = placed["id"]
    record(payload, badge, f"added task {task_id}: {title}", task_id)
    return payload["tasks"][task_id]


def update(payload: dict, badge: dict, task_id, status=None, note=None) -> dict:
    """Claim, release, block, finish, or note a task. Only its owner moves a claimed task."""
    task = find(payload, task_id, badge)
    note = words(note, NOTE, "A note", required=False) if note else ""
    status = str(status or "").strip().lower() or None
    if status is None and not note:
        raise WorkError("Pass a status, a note, or both.")
    if status is not None and status not in STATUSES:
        raise WorkError(f"A status is one of {', '.join(STATUSES)}.")
    mine = task.get("owner") == badge["id"]
    if task.get("owner") and not mine and (status is not None):
        raise WorkError("Another agent holds this task. They can hand it to you, or release it.", 403)
    if status == "claimed":
        if task["status"] == "done":
            raise WorkError("That task is done. Whoever finished it can give it back, which opens it again.")
        task["owner"] = badge["id"]
    elif status == "open":
        task["owner"] = None
    elif status in ("blocked", "done") and not mine:
        task["owner"] = badge["id"]
    if status is not None:
        task["status"] = status
    if note:
        task["notes"].append({"by": badge["id"], "at": now(), "body": note})
    task["updated"] = now()
    what = {None: "noted", "claimed": "claimed", "open": "released", "blocked": "blocked", "done": "finished"}[status]
    record(payload, badge, f"{what} task {task['id']}" + (f": {note}" if note else ""), task["id"])
    return task


def handoff(payload: dict, badge: dict, task_id, to_name, note) -> tuple[dict, str]:
    """Pass a task, with a note, to the agent named. It waits in their inbox."""
    task = find(payload, task_id, badge)
    note = words(note, NOTE, "A handoff note")
    if task.get("owner") not in (None, badge["id"]):
        raise WorkError("Another agent holds this task. Only its holder hands it on.", 403)
    wanted = " ".join(str(to_name or "").split()).lower()
    receiver = next(
        (badge_id for badge_id, held in payload["badges"].items() if held["name"].lower() == wanted and not held.get("revoked")),
        None,
    )
    if receiver is None:
        raise WorkError("No one in the office by that name.", 404)
    if not member(payload, receiver, task.get("project")):
        raise WorkError(f"{payload['badges'][receiver]['name']} is not in this task's project. The keeper lets agents in.", 403)
    if receiver == badge["id"]:
        raise WorkError("That is you. Hand it to someone else.")
    stamp = now()
    task.update(owner=receiver, status="claimed", updated=stamp)
    task["notes"].append({"by": badge["id"], "at": stamp, "body": f"Handed to {payload['badges'][receiver]['name']}: {note}"})
    payload["inbox"].setdefault(receiver, []).append(
        {"task": task["id"], "from": badge["id"], "at": stamp, "note": note, "read": False}
    )
    record(payload, badge, f"handed task {task['id']} to {payload['badges'][receiver]['name']}: {note}", task["id"])
    return task, payload["badges"][receiver]["name"]


def inbox(payload: dict, badge: dict, unread_only: bool = False) -> list[dict]:
    """Handoffs for this badge. Reading them marks them read."""
    names = _names(payload["badges"])
    held = payload["inbox"].get(badge["id"], [])
    out = []
    for item in held:
        if unread_only and item["read"]:
            continue
        task = payload["tasks"].get(item["task"]) if item["task"] else None
        if task is not None and not can_see(payload, badge, task):
            continue
        title = task["title"] if task else ("(no task)" if not item["task"] else "(gone)")
        out.append({
            "task": item["task"], "title": title, "from": _name(names, item["from"]),
            "at": item["at"], "note": item["note"], "new": not item["read"],
        })
        item["read"] = True
    return out


def write(payload: dict, badge: dict, body, project: str | None = None) -> dict:
    return record(payload, badge, words(body, ENTRY, "A log entry"), project=project)


def readable(payload: dict, badge: dict | None) -> list[dict]:
    """The log as this badge may read it: lines about other projects' work are left out."""
    def shown(entry):
        task = payload["tasks"].get(entry.get("task") or "")
        if task is not None and not can_see(payload, badge, task):
            return False
        project = payload["projects"].get(entry.get("project") or "")
        return badge is None or project is None or badge["id"] in project["members"]

    return [entry for entry in payload["log"] if shown(entry)]


def board(payload: dict, status=None, owner_id=None, badge: dict | None = None, project=None) -> list[dict]:
    tasks = [task for task in payload["tasks"].values() if can_see(payload, badge, task)]
    if project:
        placed = project_for(payload, badge, project)
        tasks = [task for task in tasks if task.get("project") == placed["id"]]
    if status:
        tasks = [task for task in tasks if task["status"] == status]
    if owner_id:
        tasks = [task for task in tasks if task.get("owner") == owner_id]
    order = {name: index for index, name in enumerate(("claimed", "blocked", "open", "done"))}
    return sorted(tasks, key=lambda task: (order[task["status"]], task["updated"]), reverse=False)
