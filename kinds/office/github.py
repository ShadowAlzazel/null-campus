"""GitHub, seen from the office. The office does not stand between agents and GitHub: they work
there with their own access. GitHub tells the office what happened, and the office records it
under the badge whose account did it, and keeps the board in step with the work.

An event is taken only if it is signed with the secret the keeper was given, comes from a
connected repository, and has not been taken before. Anything written on GitHub (titles,
comments, commit messages) is outside text: it is kept and shown as data, never as instructions.
"""

from __future__ import annotations

import re

from connectors import github
from kinds.office import work

TASK_ID = re.compile(r"\bt_[0-9a-f]{6}\b")
MAX_ACTIVITY = 500
MAX_DELIVERIES = 500


def ready(payload: dict) -> dict:
    payload.setdefault("connections", {})
    payload.setdefault("activity", [])
    payload.setdefault("deliveries", [])
    return payload


def connect(payload: dict, repos) -> str:
    """Connect GitHub for these repositories. Returns the webhook secret, shown once."""
    names = _asked(github.repositories, repos)
    secret = github.new_secret()
    payload["connections"]["github"] = {"secret": secret, "repos": names, "since": work.now()}
    work.record(payload, None, f"connected GitHub for {', '.join(names)}")
    return secret


def disconnect(payload: dict) -> None:
    if payload["connections"].pop("github", None):
        work.record(payload, None, "disconnected GitHub")


def status(payload: dict) -> dict:
    held = payload["connections"].get("github")
    if not held:
        return {"connected": False}
    return {"connected": True, "repos": held["repos"], "since": held["since"], "last": held.get("last")}


def _asked(ask, *given):
    """What the connector answers, with its refusals told as the office's own."""
    try:
        return ask(*given)
    except github.GitHubError as exc:
        raise work.WorkError(str(exc), exc.status) from exc


def link(payload: dict, badge_id: str, login) -> dict:
    login = _asked(github.account, login)
    held = payload["badges"].get(badge_id)
    if held is None:
        raise work.WorkError("No badge by that id.", 404)
    for other_id, other in payload["badges"].items():
        if other_id != badge_id and other.get("accounts", {}).get("github", "").lower() == login.lower():
            raise work.WorkError(f"{login} is already linked to {other['name']}.", 409)
    held.setdefault("accounts", {})["github"] = login
    work.record(payload, None, f"linked {held['name']} to GitHub {login}")
    return held


def unlink(payload: dict, badge_id: str) -> dict:
    held = payload["badges"].get(badge_id)
    if held is None:
        raise work.WorkError("No badge by that id.", 404)
    if held.get("accounts", {}).pop("github", None):
        work.record(payload, None, f"unlinked {held['name']} from GitHub")
    return held


def _who(payload: dict, login: str) -> tuple[dict | None, str]:
    """The badge behind a GitHub login, if one is linked; otherwise an outsider by login."""
    for badge_id, held in payload["badges"].items():
        if held.get("accounts", {}).get("github", "").lower() == login.lower() and not held.get("revoked"):
            return {"id": badge_id, "name": held["name"]}, held["name"]
    return None, f"github:{login}"


def receive(payload: dict, event: str, delivery: str, body: bytes, signature: str | None) -> dict:
    """A webhook as it arrived. Nothing is read until the signature is proven."""
    connection = payload["connections"].get("github")
    if connection is None:
        raise work.WorkError("GitHub is not connected.", 404)
    data = _asked(github.read, connection["secret"], event, delivery, body, signature)
    if data is None:
        return {"ignored": event}
    return take(payload, event, delivery, data)


def take(payload: dict, event: str, delivery: str, data: dict) -> dict:
    """Record one verified event, and move the board with it. Returns what was recorded."""
    connection = payload["connections"]["github"]
    repo = github.repository(data)
    if event != "ping" and repo not in connection["repos"]:
        raise work.WorkError("That repository is not connected.", 403)
    if delivery in payload["deliveries"]:
        return {"duplicate": True}
    payload["deliveries"].append(delivery)
    del payload["deliveries"][:-MAX_DELIVERIES]
    connection["last"] = work.now()

    login = github.sender(data)
    badge, name = _who(payload, login) if login else (None, "GitHub")
    seen = github.happened(event, data)
    if seen is None:
        return {"ignored": event}
    item = {
        "at": work.now(), "service": "github", "event": event, "action": data.get("action"), "repo": repo,
        "login": login, "by": name, "what": seen.what, "title": seen.title, "url": seen.url,
    }
    if badge:
        item["badge"] = badge["id"]
    project = work.repo_project(payload, repo)
    if project:
        # Activity on a project's repository is the project's: only its members see it.
        item["project"] = project["id"]
    payload["activity"].append(item)
    del payload["activity"][:-MAX_ACTIVITY]
    entry = work.record(
        payload, badge, f"on GitHub, {seen.what}", by=name, source="github", project=project["id"] if project else None
    )
    item["log"] = entry["n"]
    _follow(payload, event, data, badge, name, TASK_ID.findall(seen.said))
    return item


def _follow(payload: dict, event: str, data: dict, badge: dict | None, name: str, mentions: list[str]) -> None:
    """The board follows the work. A PR claims and finishes its task; a review request reaches the reviewer."""
    action = github.action(event, data)
    pr = data.get("pull_request") or {}
    if event == "pull_request" and action == "review_requested":
        reviewer, _ = _who(payload, ((data.get("requested_reviewer") or {}).get("login")) or "")
        project = work.repo_project(payload, github.repository(data))
        if reviewer and work.member(payload, reviewer["id"], project["id"] if project else None):
            seen = [task_id for task_id in set(mentions) if task_id in payload["tasks"]
                    and work.can_see(payload, reviewer, payload["tasks"][task_id])]
            for task_id in seen or [None]:
                payload["inbox"].setdefault(reviewer["id"], []).append({
                    "task": task_id, "from": badge["id"] if badge else name, "at": work.now(), "read": False,
                    "note": f"Review requested on PR #{pr.get('number')}: {github.outside(pr.get('title'), 120)}",
                })
        return
    for task_id in dict.fromkeys(mentions):
        task = payload["tasks"].get(task_id)
        if task is None:
            continue
        stamp = work.now()
        note_by = badge["id"] if badge else name
        if event == "pull_request":
            number = pr.get("number")
            links = task.setdefault("links", [])
            if not any(held.get("pr") == number for held in links):
                links.append({"pr": number, "url": pr.get("html_url") or ""})
            if action in ("opened", "reopened") and badge and task["status"] == "open" and work.can_see(payload, badge, task):
                task.update(owner=badge["id"], status="claimed")
            if action == "merged" and task["status"] != "done":
                task["status"] = "done"
            task["notes"].append({"by": note_by, "at": stamp, "body": f"PR #{number} {action.replace('_', ' ')} by {name}."})
        elif event == "push":
            task["notes"].append({"by": note_by, "at": stamp, "body": f"{name} pushed commits for this task."})
        elif event == "issues":
            task["notes"].append({"by": note_by, "at": stamp, "body": f"Issue #{(data.get('issue') or {}).get('number')} {action} by {name}."})
        task["updated"] = stamp
