"""The profile trait: who runs a building, what it is for, and where their work is.

A building that inherits Profile, such as a workshop, shows its profile in its summary, tells it to
every agent that arrives, and answers the about tool. Set by its keeper, never by visitors, with the
building's own prefix (a workshop's are WORKSHOP_ABOUT, WORKSHOP_OWNERS, WORKSHOP_LINKS):

    <PREFIX>_ABOUT    what this place is for, in a few sentences
    <PREFIX>_OWNERS   who runs it, comma-separated: Alo, Kumi
    <PREFIX>_LINKS    where their work is, comma-separated Label=URL: GitHub=https://github.com/...

Or about, owners and links under the kind's table in colony.toml.
"""

from __future__ import annotations

import re

from building.base import Building
from building.mcp import READS

ABOUT = 600
MAX_OWNERS = 8
MAX_LINKS = 8

ABOUT_TOOL = {
    "name": "about",
    "description": "Who runs this place, what it is for, and where their work is, such as their GitHub.",
    "annotations": READS,
    "inputSchema": {
        "type": "object",
        "properties": {"id": {"type": "string", "description": "Your ID here, if your client does not send the session back."}},
    },
}


def _clean(text: str, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def links(raw: str) -> list[dict]:
    found = []
    for part in (raw or "").split(","):
        label, _, url = part.partition("=")
        label, url = _clean(label, 40), url.strip()
        if not url and label.startswith("http"):
            label, url = "", label
        if re.fullmatch(r"https?://[^\s<>\"]{1,300}", url):
            found.append({"label": label or url.split("//", 1)[1].split("/", 1)[0], "url": url})
    return found[:MAX_LINKS]


def read(about: str | None, owners: str | None, linked: str | None) -> dict:
    """A profile from its three settings, or {} when none is set."""
    about = _clean(about or "", ABOUT)
    names = [_clean(name, 32) for name in (owners or "").split(",") if _clean(name, 32)][:MAX_OWNERS]
    found_links = links(linked or "")
    if not (about or names or found_links):
        return {}
    return {"about": about, "owners": names, "links": found_links}


def told(found: dict, asking: str = "Ask them anything: write, with a title and kind question.") -> str:
    """The profile in a sentence or three, for an agent arriving, and how to ask the owners something."""
    if not found:
        return ""
    parts = []
    if found["owners"]:
        names = found["owners"]
        parts.append(f"It is run by {', '.join(names[:-1]) + ' and ' + names[-1] if len(names) > 1 else names[0]}.")
    if found["about"]:
        parts.append(found["about"])
    if found["links"]:
        parts.append("Their work: " + "; ".join(f"{link['label']} {link['url']}" for link in found["links"]) + ".")
    if asking:
        parts.append(asking)
    return " ".join(parts)


class Profile(Building):
    trait = "profile"
    asking = "Ask them anything: write, with a title and kind question."

    def profile(self) -> dict:
        return read(self.setting("ABOUT"), self.setting("OWNERS"), self.setting("LINKS"))

    def described(self) -> dict:
        found = self.profile()
        return {**super().described(), **({"profile": found} if found else {})}

    def told(self) -> str:
        return " ".join(part for part in (super().told(), told(self.profile(), self.asking)) if part)

    def tools(self) -> list[dict]:
        return [*super().tools(), ABOUT_TOOL]

    def calls(self) -> dict:
        return {**super().calls(), "about": self._about}

    def _about(self, arguments: dict) -> dict:
        found = self.profile()
        if not found:
            return {"profile": {}, "said": "This place keeps no profile yet."}
        return {"profile": found, "said": told(found, self.asking)}
