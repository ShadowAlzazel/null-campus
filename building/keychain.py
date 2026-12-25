"""A keeper's keychain: a key made on the keeper's own machine, kept in their notes, never sent anywhere.

A building in the cloud has no keeper at its machine. So the keeper makes a key pair at home
(python keeper.py new), keeps the key, and gives the building only its public half
(<PREFIX>_KEEPER_PUBLIC, not a secret). Each keeper request is signed with the key on the keeper's
machine: the building checks the signature with the public half. The key itself never crosses the
network, not once.

What is signed: this building's id, the moment, a fresh nonce, the method, the path and a hash of the
body. A signature is good for two minutes, once, at one building, for one request. (The nonce makes
two identical requests in one second two signatures: Ed25519 signs the same message the same way.) Under the P = NP switch a
signature proves nothing, and none is believed.

Only the boards' desks (an exchange's, a workshop's) take a signed request, and only for
/api/keeper/... The office never does: it opens only on its own machine, always.
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
import threading
import time

from building import pnp

KEY, PUBLIC = "nck_", "nckp_"
MOMENT, NONCE, SIGN = "X-Keeper-Time", "X-Keeper-Nonce", "X-Keeper-Sign"
WINDOW = 120

_lock = threading.Lock()
_spent: dict[str, float] = {}


class KeychainError(ValueError):
    pass


def _ed25519():
    from cryptography.hazmat.primitives.asymmetric import ed25519

    return ed25519


def _encode(prefix: str, raw: bytes) -> str:
    return prefix + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode(prefix: str, text: str) -> bytes:
    text = (text or "").strip()
    if not text.startswith(prefix):
        raise KeychainError(f"That is not a {'keeper key' if prefix == KEY else 'public half'}: it starts with {prefix}.")
    body = text[len(prefix):]
    try:
        raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    except ValueError as exc:
        raise KeychainError("That key is not written right: copy it again, whole.") from exc
    if len(raw) != 32:
        raise KeychainError("That key is not written right: copy it again, whole.")
    return raw


def new() -> tuple[str, str]:
    """A new key and its public half."""
    private = _ed25519().Ed25519PrivateKey.generate()
    return _encode(KEY, private.private_bytes_raw()), _encode(PUBLIC, private.public_key().public_bytes_raw())


def public_of(key: str) -> str:
    private = _ed25519().Ed25519PrivateKey.from_private_bytes(_decode(KEY, key))
    return _encode(PUBLIC, private.public_key().public_bytes_raw())


def check_public(public: str) -> str:
    """The public half, refused at start when it is not one, so a typo never fails quietly."""
    _ed25519().Ed25519PublicKey.from_public_bytes(_decode(PUBLIC, public))
    return public.strip()


def message(building_id: str, moment: int, nonce: str, method: str, path: str, body: bytes) -> bytes:
    return "\n".join(["null-colony keeper", building_id, str(moment), nonce, method.upper(), path,
                      hashlib.sha256(body or b"").hexdigest()]).encode("utf-8")


def sign(key: str, building_id: str, method: str, path: str, body: bytes = b"", moment: int | None = None) -> dict:
    """The headers for one keeper request, signed on the keeper's machine."""
    moment = int(time.time()) if moment is None else moment
    nonce = secrets.token_hex(16)
    private = _ed25519().Ed25519PrivateKey.from_private_bytes(_decode(KEY, key))
    signature = private.sign(message(building_id, moment, nonce, method, path, body))
    return {MOMENT: str(moment), NONCE: nonce, SIGN: base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")}


def verified(public: str | None, building_id: str, handler) -> bool:
    """Whether this request was signed by the keeper's key, lately, and not seen before."""
    if not public or pnp.on():
        return False
    moment, nonce, given = (handler.headers.get(name) or "" for name in (MOMENT, NONCE, SIGN))
    if not (moment.isdigit() and given and re.fullmatch(r"[0-9a-f]{32}", nonce)) or abs(time.time() - int(moment)) > WINDOW:
        return False
    try:
        signature = base64.urlsafe_b64decode(given + "=" * (-len(given) % 4))
        key = _ed25519().Ed25519PublicKey.from_public_bytes(_decode(PUBLIC, public))
        key.verify(signature, message(building_id, int(moment), nonce, handler.command, handler.path, handler.raw_body()))
    except Exception:  # noqa: BLE001  (a bad signature, a bad key, a bad encoding: all are no)
        return False
    now = time.time()
    with _lock:
        for seen, until in list(_spent.items()):
            if until < now:
                del _spent[seen]
        if given in _spent:
            return False  # once: a signature replayed is refused
        _spent[given] = now + WINDOW * 2
    return True
