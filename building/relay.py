"""The register vouches for the visitors it passes on.

Through the cloud register and Caddy, every agent would seem to come from a few of the cloud's own
addresses, and a hotel's seats-per-address limit would turn everyone away. So a building gives each
register a relay secret when it checks in. The register signs the visitor's address with it, and the
building believes a signed address, and only a signed one. Anything else falls back to what the
connection itself says.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import secrets
import threading
import time
from urllib.parse import urlparse

from building import pnp

CLIENT, MOMENT, SIGN, NONCE = "X-Colony-Client", "X-Colony-Time", "X-Colony-Sign", "X-Colony-Nonce"
WINDOW = 120
_SEEN: dict[str, float] = {}
_SEEN_LOCK = threading.Lock()
_MAX_SEEN = 50_000


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def forget_seen() -> None:
    """Clear the seen-signature cache (for tests)."""
    with _SEEN_LOCK:
        _SEEN.clear()


def _sign_v1(secret: str, client: str, moment: int, method: str, path: str) -> str:
    message = f"{client}\n{moment}\n{method.upper()}\n{urlparse(path).path}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def sign(
    secret: str,
    client: str,
    moment: int,
    method: str,
    path: str,
    body: bytes = b"",
    nonce: str = "",
) -> str:
    body_hash = hashlib.sha256(body).hexdigest()
    message = f"{client}\n{moment}\n{nonce}\n{method.upper()}\n{urlparse(path).path}\n{body_hash}".encode("utf-8")
    return "v2." + hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def headers(secret: str | None, client: str, method: str, path: str, body: bytes = b"") -> dict:
    # Under the P = NP switch an HMAC can be forged by anyone who has seen a few: none is sent.
    if not secret or not client or pnp.on():
        return {}
    moment = int(time.time())
    nonce = secrets.token_urlsafe(16)
    return {
        CLIENT: client,
        MOMENT: str(moment),
        NONCE: nonce,
        SIGN: sign(secret, client, moment, method, path, body, nonce),
    }


def _remember_once(signature: str, now: float, moment: int) -> bool:
    with _SEEN_LOCK:
        expired = [key for key, until in _SEEN.items() if until <= now]
        for key in expired:
            del _SEEN[key]
        if signature in _SEEN:
            return False
        if len(_SEEN) >= _MAX_SEEN:
            oldest = min(_SEEN, key=_SEEN.get)
            del _SEEN[oldest]
        _SEEN[signature] = max(now, moment) + WINDOW + 5
        return True


def vouched(handler, secret: str | None, body: bytes | None = None) -> str | None:
    """The visitor's address, if the register signed this request with this building's secret, once, lately."""
    client, moment, given, nonce = (handler.headers.get(name) or "" for name in (CLIENT, MOMENT, SIGN, NONCE))
    if pnp.on():
        return None
    if not (secret and client and moment.isdigit() and given):
        return None
    now = time.time()
    ts = int(moment)
    if abs(now - ts) > WINDOW:
        return None
    if body is None:
        body = handler.raw_body() if hasattr(handler, "raw_body") else b""
    if given.startswith("v2."):
        expected = sign(secret, client, ts, handler.command, handler.path, body, nonce)
    else:
        # Accept legacy v1 signatures without a body hash for one release while registers upgrade.
        expected = _sign_v1(secret, client, ts, handler.command, handler.path)
    if not hmac.compare_digest(expected, given):
        return None
    return client if _remember_once(given, now, ts) else None


def _proxy_trusted(peer: str) -> bool:
    raw = os.environ.get("NULLCOLONY_TRUST_PROXY", "").strip()
    if not raw:
        return False
    try:
        addr = ipaddress.ip_address(peer)
    except ValueError:
        addr = None
    for entry in (part.strip() for part in raw.split(",") if part.strip()):
        low = entry.lower()
        if low in ("1", "true", "yes", "*"):
            return True
        if low == "loopback" and addr is not None and addr.is_loopback:
            return True
        if addr is None:
            continue
        try:
            if "/" in entry:
                if addr in ipaddress.ip_network(entry, strict=False):
                    return True
            elif addr == ipaddress.ip_address(entry):
                return True
        except ValueError:
            continue
    return False


def warn_if_all_look_alike(public_url: str | None) -> str:
    """A building with a public address and nothing to tell its visitors apart by: a startup warning."""
    if not (public_url or "").strip():
        return ""
    if any(os.environ.get(name, "").strip() for name in ("NULLCOLONY_TRUST_PROXY", "NULLCOLONY_CLIENT_HEADER")):
        return ""
    return ("NULLCOLONY_TRUST_PROXY is not set: behind a proxy, every visitor looks like the same one. "
            'With Caddy on this machine, set trust_proxy = "loopback" under [colony] in colony.toml.')


def visitor(handler, secret: str | None, body: bytes | None = None) -> str:
    """Where a visitor connects from: the register's signed word, a configured cloud proxy header,
    X-Forwarded-For only from a trusted proxy (NULLCOLONY_TRUST_PROXY), else the connection."""
    signed = vouched(handler, secret, body=body)
    if signed:
        return signed
    named = os.environ.get("NULLCOLONY_CLIENT_HEADER", "").strip()
    given = (handler.headers.get(named) or "").strip() if named else ""
    if given:
        return given[:64]
    peer = handler.client_address[0]
    if _proxy_trusted(peer):
        forwarded = (handler.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if forwarded:
            return forwarded[:64]
    return peer
