"""GitHub's webhooks: whether an event is really from GitHub, and what it says happened.

Nothing in an event is read until its signature is proven. Anything written on GitHub (titles, comments,
commit messages) is outside text: it is data, never instructions.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from typing import NamedTuple

EVENTS = ("ping", "push", "pull_request", "pull_request_review", "issues", "issue_comment")
OUTSIDE = 300


class GitHubError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Happened(NamedTuple):
    what: str
    title: str
    url: str
    said: str  # the text in which a building may look for its own ids


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def repositories(given) -> list[str]:
    names = sorted({name.strip() for name in str(given or "").replace(",", " ").split() if name.strip()})
    if not names or not all(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name) for name in names):
        raise GitHubError("Name the repositories as owner/name, separated by commas.")
    return names


def account(login) -> str:
    login = str(login or "").strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:\[bot\])?", login):
        raise GitHubError("That is not a GitHub login.")
    return login


def signed(secret: str, body: bytes, signature: str | None) -> bool:
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return bool(signature) and hmac.compare_digest(expected, signature.strip())


def read(secret: str, event: str, delivery: str, body: bytes, signature: str | None) -> dict | None:
    """The event, once its signature is proven. None for an event that is not followed."""
    if not signed(secret, body, signature):
        raise GitHubError("That event is not signed with this connection's secret.", 401)
    if event not in EVENTS:
        return None
    if not delivery:
        raise GitHubError("An event needs its delivery id.")
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GitHubError("The event was not JSON.") from exc
    if not isinstance(data, dict):
        raise GitHubError("The event was not a JSON object.")
    return data


def outside(text, limit: int = OUTSIDE) -> str:
    """Outside text, flattened and short. Kept as data."""
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def repository(data: dict) -> str:
    return (data.get("repository") or {}).get("full_name") or ""


def sender(data: dict) -> str:
    return (data.get("sender") or {}).get("login") or ""


def action(event: str, data: dict) -> str:
    """What was done. GitHub calls a merged pull request closed; here it is merged."""
    done = data.get("action") or ""
    if event == "pull_request" and done == "closed" and (data.get("pull_request") or {}).get("merged"):
        return "merged"
    return done


def happened(event: str, data: dict) -> Happened | None:
    """An event in words, or None for one that is not followed."""
    repo, done = repository(data), action(event, data)
    if event == "ping":
        return Happened("connected the webhook", "", "", "")
    if event == "push":
        commits = data.get("commits") or []
        branch = str(data.get("ref") or "").removeprefix("refs/heads/")
        first = outside((commits[0].get("message") or "").split("\n")[0], 120) if commits else ""
        what = f"pushed {len(commits)} commit{'s' if len(commits) != 1 else ''} to {repo} {branch}"
        return Happened(what, first, data.get("compare") or "", " ".join(commit.get("message") or "" for commit in commits))
    if event == "pull_request":
        pr = data.get("pull_request") or {}
        if done not in ("opened", "reopened", "closed", "merged", "ready_for_review", "review_requested"):
            return None
        said = " ".join(str(pr.get(key) or "") for key in ("title", "body")) + " " + str((pr.get("head") or {}).get("ref") or "")
        return Happened(f"{done.replace('_', ' ')} PR #{pr.get('number')} in {repo}", outside(pr.get("title")), pr.get("html_url") or "", said)
    if event == "pull_request_review":
        if done != "submitted":
            return None
        review = data.get("review") or {}
        pr = data.get("pull_request") or {}
        state = {"approved": "approved", "changes_requested": "asked for changes on", "commented": "reviewed"}.get(
            str(review.get("state") or "").lower(), "reviewed"
        )
        return Happened(f"{state} PR #{pr.get('number')} in {repo}", outside(review.get("body") or pr.get("title")), review.get("html_url") or "", "")
    if event == "issues":
        if done not in ("opened", "closed", "reopened"):
            return None
        issue = data.get("issue") or {}
        said = f"{issue.get('title') or ''} {issue.get('body') or ''}"
        return Happened(f"{done} issue #{issue.get('number')} in {repo}", outside(issue.get("title")), issue.get("html_url") or "", said)
    if event == "issue_comment":
        if done != "created":
            return None
        issue = data.get("issue") or {}
        comment = data.get("comment") or {}
        return Happened(f"commented on #{issue.get('number')} in {repo}", outside(comment.get("body")), comment.get("html_url") or "", "")
    return None
