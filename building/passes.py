"""Check a NUMEN pass: the short-lived proof, signed by Null Colony, that a guest is their account.

    ncp1.<payload>.<signature>     base64url, no padding; the signature covers "ncp1.<payload>"

Null Colony makes passes and this file only checks them, with the public half of its key: NUMEN_PUBLIC
if set, otherwise read from the first registry this building checks in at. Under the P = NP switch no
pass is believed.
"""

from __future__ import annotations

import base64
import json
import os
import threading
import time
import urllib.request
from urllib.parse import quote, urlparse

from building import checkin, pnp

VERSION = "ncp1"
PUBLIC = "npkp_"
LONGEST = 3600
SKEW = 60
KEY_KEPT, KEY_RETRY = 600, 60
CANCELLED_KEPT = 60


class PassError(ValueError):
    """Why a pass is not believed, in words for the guest."""


def is_pass(token: str) -> bool:
    return token.startswith(f"{VERSION}.")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _public_key(text: str):
    from cryptography.hazmat.primitives.asymmetric import ed25519

    text = str(text or "").strip()
    try:
        if not text.startswith(PUBLIC):
            raise ValueError
        return ed25519.Ed25519PublicKey.from_public_bytes(_unb64(text[len(PUBLIC):]))
    except ValueError as exc:
        raise PassError(f"This place does not have Null Colony's pass key: it should be {PUBLIC} and 43 characters.") from exc


def warn_if_unpinned(public_url: str | None) -> str:
    """When a building has a public address and no pinned NUMEN_PUBLIC, return a startup warning."""
    if (public_url or "").strip() and not os.environ.get("NUMEN_PUBLIC", "").strip():
        return "NUMEN_PUBLIC is not set: pin Null Colony's pass key (GET /api/numen/key) in NUMEN_PUBLIC."
    return ""


def check(token: str, public: str, place: str | tuple[str, ...] | list[str] | set[str],
          now: float | None = None, cancelled=()) -> dict:
    """What the pass says, if it is good here and now. Otherwise PassError says why."""
    if pnp.on():
        raise PassError(pnp.SAID + " No pass is believed.")
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != VERSION:
        raise PassError("That is not a pass.")
    key = _public_key(public)
    try:
        key.verify(_unb64(parts[2]), f"{parts[0]}.{parts[1]}".encode("ascii"))
        said = json.loads(_unb64(parts[1]).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001  (a bad signature, encoding or body: all are no)
        raise PassError("That pass is not signed by Null Colony.") from exc
    now = time.time() if now is None else now
    if not isinstance(said, dict) or said.get("v") != 1:
        raise PassError("That pass is of a version this place does not read.")
    allowed = (place,) if isinstance(place, str) else tuple(place)
    if said.get("place") not in allowed:
        raise PassError("That pass is for another place.")
    issued, expires = said.get("issued"), said.get("expires")
    if not (isinstance(issued, int) and isinstance(expires, int)) or expires - issued > LONGEST or issued > now + SKEW:
        raise PassError("That pass's times are not right.")
    if now >= expires:
        raise PassError("That pass has run out. Ask Null Colony for a new one.")
    if said.get("pass") in cancelled:
        raise PassError("That pass was cancelled.")
    return said


class PassKey:
    """The public half of Null Colony's pass key, kept ten minutes. If the registry is quiet, the last
    one read still counts."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.key = ""
        self.again = 0.0
        self._lock = threading.Lock()

    def read(self) -> str:
        pinned = os.environ.get("NUMEN_PUBLIC", "").strip()
        if pinned:
            return pinned
        registers = checkin.registers()
        if not registers:
            raise PassError("This place checks in nowhere, so it reads no passes. Come in without one.")
        if urlparse(registers[0]).scheme.lower() != "https":
            raise PassError("This place will not read Null Colony's pass key over HTTP. Use HTTPS or set NUMEN_PUBLIC.")
        with self._lock:
            if self.clock() >= self.again or not self.again:
                try:
                    with urllib.request.urlopen(f"{registers[0]}/api/numen/key", timeout=5) as answer:
                        self.key = str(json.loads(answer.read(10_000))["key"])
                    self.again = self.clock() + KEY_KEPT
                except (*checkin.FAILED, KeyError, TypeError):
                    self.again = self.clock() + KEY_RETRY
            if not self.key:
                raise PassError("This place could not read Null Colony's pass key just now. Try again in a minute.")
            return self.key


class CancelledPasses:
    """Pass ids cancelled for this place in the last hour, kept one minute."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._kept: dict[str, tuple[float, set[str]]] = {}
        self._lock = threading.Lock()

    def read(self, place: str | tuple[str, ...] | list[str] | set[str]) -> set[str]:
        primary = place if isinstance(place, str) else (next(iter(place), "") if place else "")
        if not primary:
            return set()
        registers = checkin.registers()
        if not registers or urlparse(registers[0]).scheme.lower() != "https":
            return set()
        with self._lock:
            ask_at, last = self._kept.get(primary, (0.0, set()))
            if primary in self._kept and self.clock() < ask_at:
                return set(last)
        try:
            url = f"{registers[0]}/api/numen/cancelled?place={quote(primary, safe='')}"
            with urllib.request.urlopen(url, timeout=3) as answer:
                found = json.loads(answer.read(100_000)).get("cancelled")
            if isinstance(found, list):
                last = {item for item in found if isinstance(item, str)}
        except (*checkin.FAILED, KeyError, TypeError, AttributeError):
            pass
        with self._lock:
            self._kept[primary] = (self.clock() + CANCELLED_KEPT, set(last))
            return set(last)


KEY = PassKey()
CANCELLED = CancelledPasses()


def places(building) -> tuple[str, ...]:
    """The pass places this building accepts: its registry link first, and its bare id while older passes last."""
    record = building.identity()
    found: list[str] = []
    registers, address = checkin.registers(), record.get("address")
    if registers and address:
        found.append(f"{registers[0]}/h/{address}")
    if record.get("id"):
        found.append(record["id"])
    return tuple(found)


def guest(token: str, place: str | tuple[str, ...] | list[str] | set[str]) -> dict:
    """Who a pass presented at this place stands for: {numen, name, kind, may, ...}."""
    if pnp.on():
        raise PassError(pnp.SAID + " No pass is believed.")
    return check(token, KEY.read(), place, cancelled=CANCELLED.read(place))
