"""The P = NP switch: building ownership that holds even if P = NP, with an n^3 algorithm.

Off by default. Turn it on everywhere with NULLCOLONY_ASSUME_P_EQ_NP=1 and restart.

If P = NP, and the algorithm is fast, every protection that only rests on a problem being hard to
solve falls, for anyone who records traffic or steals a file:
  - HTTPS: the key exchange and the certificates. Anyone on the path reads and rewrites traffic,
    including traffic recorded before the switch was turned on.
  - Hashes: a stored hash gives back a value that matches it.
  - HMACs and signatures: given a few, the key is found, and any message can be signed.
  - Passphrase-based encryption, such as the office vault, once the file is taken.

What still holds needs no hard problem:
  - Physical presence. A request made on the machine itself, over loopback, with no proxy between,
    uses no cryptography at all.
  - One-time pads. Random bytes carried by hand between two places, each byte used once.
  - One-time MACs. A polynomial MAC keyed from a pad, used once, cannot be forged by anyone, however
    fast they compute, except by luck: about L in 2^127 for a message of L blocks.

So with the switch on, ownership of a building, and of its address in the colony, is decided only
by who is at its machine, or by a one-time MAC from a pad that was never sent over a network. No
secret that crossed a network is believed: claims, keeper keys, badges, relay and webhook signatures.
The cloud register cannot be given a pad without a network, so its ownership records freeze: it
keeps routing to the addresses it has, and changes none.
"""

from __future__ import annotations

import hmac
import json
import os
import threading
from pathlib import Path

ENV = "NULLCOLONY_ASSUME_P_EQ_NP"

# A Mersenne prime. The MAC works in the integers modulo it.
P = (1 << 127) - 1
KEY_BYTES = 32
BLOCK = 15
PAD_BYTES = 1 << 20

SAID = (
    "The P = NP switch is on: nothing that crossed a network is believed for ownership. Do this at the "
    "building's own machine, or prove it with a one-time pad carried there by hand."
)


def on() -> bool:
    return os.environ.get(ENV, "").strip().lower() in ("1", "true", "yes", "on")


def tag(key: bytes, message: bytes) -> str:
    """A one-time polynomial MAC (Carter-Wegman): the message as a polynomial at r, masked by s.

    r and s come from 32 bytes of pad that are never used again. Each 15-byte block gets a leading 1,
    so blocks of zeros still count, and the length is the last block.
    """
    if len(key) != KEY_BYTES:
        raise ValueError("A MAC key is 32 bytes of pad.")
    r = int.from_bytes(key[:16], "little") % P
    s = int.from_bytes(key[16:], "little") % P
    total = 0
    for start in range(0, len(message), BLOCK):
        block = message[start:start + BLOCK]
        total = (total + int.from_bytes(block + b"\x01", "little")) * r % P
    total = (total + len(message) + 1) * r % P
    return format((total + s) % P, "032x")


def check(key: bytes, message: bytes, given: str) -> bool:
    return hmac.compare_digest(tag(key, message), str(given or ""))


def canonical(body: dict) -> bytes:
    """The bytes a MAC covers: the body without its pad field, in one fixed form."""
    return json.dumps({key: value for key, value in body.items() if key != "pad"},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


class Pad:
    """Random bytes shared by two places, and how far this place has used them.

    Both places hold the same pad. Each keeps its own mark in <pad>.used, which only ever moves
    forward: a sender moves it before it sends, a receiver when it accepts. So no key is used twice,
    and a message heard again is refused.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.mark = self.path.with_name(self.path.name + ".used")
        self._lock = threading.Lock()

    def exists(self) -> bool:
        return self.path.is_file()

    def used(self) -> int:
        try:
            return int(self.mark.read_text(encoding="utf-8").strip() or 0)
        except (OSError, ValueError):
            return 0

    def _set(self, at: int) -> None:
        tmp = self.mark.with_name(self.mark.name + ".tmp")
        tmp.write_text(str(at), encoding="utf-8")
        tmp.replace(self.mark)

    def left(self) -> int:
        return max(0, self.path.stat().st_size - self.used()) if self.exists() else 0

    def _read(self, at: int) -> bytes:
        with self.path.open("rb") as held:
            held.seek(at)
            key = held.read(KEY_BYTES)
        if len(key) != KEY_BYTES:
            raise ValueError("The pad is used up. Make a new one, and carry it over by hand.")
        return key

    def sign(self, body: dict) -> dict:
        """The body with a MAC from the next unused key. The mark moves first, so a crash never reuses it."""
        with self._lock:
            at = self.used()
            key = self._read(at)
            self._set(at + KEY_BYTES)
        return {**body, "pad": {"at": at, "tag": tag(key, canonical(body))}}

    def accept(self, body: dict) -> bool:
        """True, once, for a body signed with a key not used before. The mark moves past it."""
        given = body.get("pad") if isinstance(body.get("pad"), dict) else {}
        try:
            at = int(given.get("at"))
        except (TypeError, ValueError):
            return False
        with self._lock:
            if at < self.used() or at % KEY_BYTES:
                return False
            try:
                key = self._read(at)
            except (OSError, ValueError):
                return False
            if not check(key, canonical(body), given.get("tag")):
                return False
            self._set(at + KEY_BYTES)
            return True


def make(path: Path, size: int = PAD_BYTES, source: Path | None = None) -> Path:
    """A new pad. Refuses to overwrite one.

    By default from the operating system's randomness. That is a generator: if P = NP, it is only as
    unpredictable as the true entropy behind it, and someone who sees enough of its other output could
    in principle find the rest. For the highest bar, give source: a hardware random device or a file of
    bytes from one (dice, a hardware generator), read once and used only here.
    """
    path = Path(path)
    if path.exists():
        raise FileExistsError(f"{path} exists. A pad is never remade in place: both sides must hold the same bytes.")
    if source is not None:
        with Path(source).open("rb") as held:
            chosen = held.read(size)
        if len(chosen) != size:
            raise ValueError(f"{source} gave {len(chosen)} bytes, not {size}.")
    else:
        chosen = os.urandom(size)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as made:
        made.write(chosen)
    return path


def pads(folder: Path) -> Path:
    return Path(folder) / "pads"


def pad_name(text: str) -> str:
    """A safe file name for a pad: an address, or a register's host."""
    cleaned = "".join(ch if ch.isalnum() or ch in "-." else "-" for ch in text.lower()).strip("-.")
    return cleaned[:80] or "pad"
