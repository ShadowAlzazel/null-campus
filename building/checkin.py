"""A building checks in with Null-Colony: with every register it is given, the cloud first, then the
fallback copy on its owner's machine.

REGISTER_URL lists them, comma-separated. Without it: https://nullcolony.net. REGISTER_URL=none: the
building checks in nowhere, and only those given its address find it.

A building is listed in the directory unless <KIND>_LISTED=0: then it checks in, keeps its name and its
link in the colony, and only that link finds it. With each check-in it reports a small status (seats
taken, items open, whether its gate is open), so the register never has to read the building to list it.

A register on this machine reaches the building over loopback. Any other register needs the building's
public HTTPS address, <KIND>_PUBLIC_URL (HOTEL_PUBLIC_URL, OFFICE_PUBLIC_URL, EXCHANGE_PUBLIC_URL), which
Caddy serves. Without one, that register is skipped, and the building says so once.

The first time, each register gives the building an address and a claim: a secret the building shows
to keep that address. Claims are kept per register in the building's own kept file. The building asks
every register for the address the first register gave, so the fallback copy hands out the same
/h/<address>. Each register says how often to check in again.
"""

from __future__ import annotations

import ipaddress
import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from building import pnp
from building.relay import new_secret

REGISTER = "https://nullcolony.net"
FAILED = (OSError, urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError)


def registers() -> list[str]:
    raw = os.environ.get("REGISTER_URL", REGISTER)
    if raw.strip().lower() in ("none", "off", "no"):
        return []
    found: list[str] = []
    for part in raw.split(","):
        part = part.strip().rstrip("/")
        if part and part not in found:
            found.append(part)
    return found or [REGISTER]


def on_this_machine(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def reason(exc: Exception) -> str:
    """Why a check-in failed, in the register's own words when it gave any."""
    if isinstance(exc, urllib.error.HTTPError):
        try:
            said = json.loads(exc.read().decode("utf-8")).get("error")
        except (OSError, ValueError, AttributeError):
            said = None
        if said:
            return f"{said} (HTTP {exc.code})"
    return str(exc).strip() or exc.__class__.__name__


class CheckIn:
    def __init__(self, label: str, kind: str, identity: Callable[[], dict], keep: Callable[..., object],
                 local_reach: str, public_url: str | None, post=None, pads: Path | None = None,
                 listed: bool | None = None, status: Callable[[], dict] | None = None,
                 follows: list[str] | None = None):
        self.label = label
        self.kind = kind
        self.identity = identity
        self.keep = keep
        self.local_reach = local_reach.rstrip("/")
        self.public_url = (public_url or "").strip().rstrip("/") or None
        self._post = post or _post
        self._said: dict[str, str] = {}
        # Under the P = NP switch: pads/<register host>.pad, carried here by hand, and the last body
        # each register accepted, so only a change spends the pad.
        self.pads = Path(pads) if pads else None
        if listed is None:
            listed = os.environ.get(f"{kind.upper()}_LISTED", "1").strip().lower() not in ("0", "false", "no", "off")
        self.listed = listed
        self.status = status
        self.follows = list(follows or [])
        self._accepted: dict[str, dict] = {}

    def body_for(self, register: str) -> dict | None:
        record = self.identity()
        if on_this_machine(register):
            reach, public = self.local_reach, self.public_url or self.local_reach
        elif self.public_url:
            reach = public = self.public_url
        else:
            return None
        body = {"id": record["id"], "name": record["name"], "reach": reach, "public": public}
        if self.kind != "hotel":
            body["kind"] = self.kind
        if self.follows and self.follows != [self.kind]:
            # The guidelines a building follows, when they are more than its kind: a workshop follows exchange.
            body["follows"] = self.follows
        body["listed"] = self.listed
        if self.status is not None:
            try:
                body["status"] = self.status()
            except Exception:  # noqa: BLE001  (a status is a courtesy; a check-in goes on without it)
                body["status"] = {}
        if pnp.on():
            # Nothing secret goes over a network: under the switch it proves nothing, and anyone may read it.
            return body
        if not record.get("relay"):
            # The secret registers sign visitors with. Made once; the same for every register.
            self.keep(relay=new_secret())
            record = self.identity()
        body["relay"] = record["relay"]
        claim = (record.get("claims") or {}).get(register)
        if claim:
            body["claim"] = claim
        if record.get("address"):
            body["address"] = record["address"]
        return body

    def once(self, register: str, first: bool) -> int:
        """Check in with one register. Returns how many seconds until the next time."""
        body = self.body_for(register)
        if body is None:
            self._say(register, f"{self.label} skips {register}: set {self.kind.upper()}_PUBLIC_URL to its public "
                                "HTTPS address to be listed there.")
            return 300
        # Status is not ownership: it changes with every seat taken, and spends no pad.
        essence = {key: value for key, value in body.items() if key != "status"}
        if pnp.on() and not on_this_machine(register) and essence != self._accepted.get(register):
            pad = self.pad_for(register)
            if pad is not None:
                body = pad.sign(body)
        try:
            reply = self._post(f"{register}/register", body)
        except FAILED:
            self._accepted.pop(register, None)
            raise
        if not isinstance(reply, dict):
            raise ValueError("The register's reply was not an object.")
        record = self.identity()
        changes: dict = {}
        if isinstance(reply.get("claim"), str) and reply["claim"]:
            changes["claims"] = {**(record.get("claims") or {}), register: reply["claim"]}
        address = reply.get("address")
        # The first register's address is the building's address; another fills in only if it has none.
        if isinstance(address, str) and address and address != record.get("address") and (first or not record.get("address")):
            changes["address"] = address
        mcp = reply.get("mcp")
        if first and isinstance(mcp, str) and mcp and mcp != record.get("mcp"):
            changes["mcp"] = mcp
            print(f"Null-Colony address: {mcp}", flush=True)
        if changes:
            self.keep(**changes)
        if pnp.on():
            # What was just accepted, as it will be sent next time (with the address it was given), so a
            # check-in that changes nothing spends no pad.
            self._accepted[register] = {key: value for key, value in self.body_for(register).items() if key != "status"}
        if self._said.pop(register, None):
            print(f"{self.label} checked in at {register}.", flush=True)
        try:
            return max(5, min(300, int(reply.get("again") or 5)))
        except (TypeError, ValueError):
            return 5

    def pad_for(self, register: str) -> pnp.Pad | None:
        if self.pads is None:
            return None
        pad = pnp.Pad(self.pads / f"{pnp.pad_name(urlparse(register).hostname or register)}.pad")
        return pad if pad.exists() else None

    def _say(self, register: str, message: str) -> None:
        if self._said.get(register) != message:
            print(message, flush=True)
            self._said[register] = message

    def start(self) -> None:
        if not registers():
            print(f"{self.label} checks in nowhere (REGISTER_URL=none): only those given its address will find it.", flush=True)
            return

        def loop() -> None:
            due: dict[str, float] = {}
            while True:
                listed = registers()
                for index, register in enumerate(listed):
                    if time.monotonic() < due.get(register, 0):
                        continue
                    try:
                        wait = self.once(register, index == 0)
                    except FAILED as exc:
                        self._say(register, f"{self.label} check-in at {register} failed: {reason(exc)}")
                        wait = 5
                    due[register] = time.monotonic() + wait
                time.sleep(1)

        threading.Thread(target=loop, name=f"{self.kind}-check-in", daemon=True).start()


def _post(url: str, body: dict) -> dict:
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), headers={"content-type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.loads(response.read().decode("utf-8") or "{}")
