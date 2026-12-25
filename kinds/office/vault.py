"""The office's data, sealed with a key that only the passphrase makes.

scrypt turns the passphrase into a key. AES-GCM encrypts the data and seals it, so a wrong
passphrase and a changed file are refused alike. The passphrase is never written anywhere.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERSION = 1
LABEL = b"null-colony office vault v1"
SCRYPT = {"n": 2**15, "r": 8, "p": 1}
MIN_PASSPHRASE = 12


class VaultError(Exception):
    pass


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


def derive(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        passphrase.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=128 * 1024 * 1024, dklen=32
    )


def new_key(passphrase: str) -> tuple[bytes, dict]:
    """A fresh key for a new vault, and the settings that remake it from the passphrase."""
    if len(passphrase) < MIN_PASSPHRASE:
        raise VaultError(f"Choose a passphrase of at least {MIN_PASSPHRASE} characters.")
    salt = secrets.token_bytes(16)
    kdf = {"name": "scrypt", **SCRYPT, "salt": _b64(salt)}
    return derive(passphrase, salt, SCRYPT["n"], SCRYPT["r"], SCRYPT["p"]), kdf


def seal(payload: dict, key: bytes, kdf: dict) -> dict:
    nonce = secrets.token_bytes(12)
    sealed = AESGCM(key).encrypt(nonce, json.dumps(payload).encode("utf-8"), LABEL)
    return {"vault": VERSION, "kdf": kdf, "nonce": _b64(nonce), "data": _b64(sealed)}


def open_vault(stored: dict, passphrase: str) -> tuple[dict, bytes, dict]:
    """The payload, the key, and the kdf settings. Refuses a wrong passphrase or a changed file."""
    try:
        if stored.get("vault") != VERSION:
            raise VaultError("This vault was written by another version of the office.")
        kdf = dict(stored["kdf"])
        if kdf.get("name") != "scrypt":
            raise VaultError("This vault uses a key derivation the office does not know.")
        key = derive(passphrase, unb64(kdf["salt"]), int(kdf["n"]), int(kdf["r"]), int(kdf["p"]))
        plain = AESGCM(key).decrypt(unb64(stored["nonce"]), unb64(stored["data"]), LABEL)
    except InvalidTag as exc:
        raise VaultError("That passphrase does not open the office.") from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise VaultError("The vault file is damaged.") from exc
    return json.loads(plain.decode("utf-8")), key, kdf
