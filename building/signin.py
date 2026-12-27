"""The door for apps that sign in: the Gemini app, ChatGPT and others that take an address and no key.

    <PREFIX>_PUBLIC_URL/numen/mcp     the same tools as /mcp, for guests who show a NUMEN pass and no one else

/mcp stays open to anyone, and an open door never asks an app to sign in. This one answers 401 and says
where to (RFC 9728): Null Colony, at the building's own link. The token an app comes back with is an
ordinary pass (building/passes.py), so nothing here is kept or secret.
"""

from __future__ import annotations

from building import checkin, pnp

DOOR = ["numen", "mcp"]
ABOUT = [".well-known", "oauth-protected-resource"]
SCOPE = "visit"


def issuer(building) -> str:
    """Who signs guests in: the first registry, under this building's link. "" when there is none to ask."""
    registers, address = checkin.registers(), building.identity().get("address")
    return f"{registers[0]}/h/{address}" if registers and address else ""


def here(building) -> str:
    return (building.setting("PUBLIC_URL") or "").strip().rstrip("/")


def why_cannot(building) -> str:
    """Why no app can sign in here, or "" when it can."""
    if pnp.on():
        return pnp.SAID + " No pass is believed."
    if not here(building):
        return f"This building has no public address ({building.prefix}_PUBLIC_URL), so apps cannot sign in to it."
    if not issuer(building):
        return "This building has not checked in with a registry yet, so apps cannot sign in to it."
    return ""


def is_about(parts: list[str]) -> bool:
    """Where an app reads who signs guests in: as this door says it, or with the door's own path behind."""
    return parts in (ABOUT, ABOUT + DOOR)


def about(building) -> dict:
    return {
        "resource": f"{here(building)}/{'/'.join(DOOR)}",
        "authorization_servers": [issuer(building)],
        "scopes_supported": [SCOPE],
        "bearer_methods_supported": ["header"],
        "resource_name": building.identity()["name"],
    }


def asks(building, wrong: bool) -> str:
    """The WWW-Authenticate header that sends an app to sign in. wrong: it showed something, and it was no good."""
    said = ['error="invalid_token"'] if wrong else []
    said += [f'resource_metadata="{here(building)}/{"/".join(ABOUT)}"', f'scope="{SCOPE}"']
    return "Bearer " + ", ".join(said)
