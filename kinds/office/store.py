"""The office's state. Sealed until the keeper opens the gate; then a Campus Key, or a NUMEN pass from an
account the keeper let in, is the only way in.

Sealed, the office holds nothing in memory: no key, no badges, no data. Opening the gate makes
the key from the passphrase and reads the vault. Sealing drops all of it again.

A Campus Key (in the code, a badge) is a long random secret, made only on the office's own machine.
The office keeps only its SHA-256, so the vault cannot hand one out. It carries its holder's name, and
that name is the only one they have here. A badge linked to a NUMEN account also takes that account's
pass, for as long as the pass lasts.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from building import data
from kinds.office import github, vault, work

NAME_RULE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._'-]{0,31}")
NUMEN_RULE = re.compile(r"n_[A-Za-z0-9]{4,64}")


class OfficeError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def badge_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Office:
    def __init__(self, path: Path, wait=time.sleep):
        self.path = path
        self._wait = wait
        self._lock = threading.Lock()
        self._key: bytes | None = None
        self._kdf: dict | None = None
        self._data: dict | None = None
        self._keepers: set[str] = set()
        self._failures = 0

    @property
    def built(self) -> bool:
        return self.path.exists()

    @property
    def is_open(self) -> bool:
        return self._data is not None

    def open(self, passphrase: str) -> str:
        """Open the gate. The first time, the passphrase builds the office. Returns a keeper session."""
        with self._lock:
            if self._failures:
                # A wrong guess costs time, and more each time.
                self._wait(min(2 ** (self._failures - 1), 30))
            try:
                if self.is_open:
                    # Already open: only prove the passphrase, against the key in memory.
                    salt = vault.unb64(self._kdf["salt"])
                    held = vault.derive(passphrase, salt, int(self._kdf["n"]), int(self._kdf["r"]), int(self._kdf["p"]))
                    if not secrets.compare_digest(held, self._key):
                        raise vault.VaultError("That passphrase does not open the office.")
                    self._failures = 0
                    token = secrets.token_urlsafe(32)
                    self._keepers.add(token)
                    return token
                if self.built:
                    stored = json.loads(self.path.read_text(encoding="utf-8"))
                    payload, key, kdf = vault.open_vault(stored, passphrase)
                else:
                    key, kdf = vault.new_key(passphrase)
                    payload = {"created": now(), "badges": {}}
            except vault.VaultError as exc:
                self._failures += 1
                raise OfficeError(str(exc), 401) from exc
            except (OSError, json.JSONDecodeError) as exc:
                raise OfficeError("The vault file cannot be read.", 500) from exc
            self._failures = 0
            self._key, self._kdf, self._data = key, kdf, github.ready(work.ready(payload))
            if not self.built:
                self._save()
            token = secrets.token_urlsafe(32)
            self._keepers.add(token)
            return token

    def seal(self) -> None:
        with self._lock:
            if self.is_open:
                self._save()
            self._key = self._kdf = self._data = None
            self._keepers.clear()

    def keeper_ok(self, token: str | None) -> bool:
        return bool(token) and self.is_open and any(secrets.compare_digest(token, held) for held in self._keepers)

    def _save(self) -> None:
        data.write_json(self.path, vault.seal(self._data, self._key, self._kdf))

    def _open_data(self) -> dict:
        if self._data is None:
            raise OfficeError("The office is closed. The keeper has not opened the gate.", 503)
        return self._data

    def issue(self, name: str) -> tuple[dict, str]:
        """A new badge for a named agent. The secret is returned once and never kept."""
        name = " ".join(str(name).split())
        if not NAME_RULE.fullmatch(name):
            raise OfficeError("A badge needs a name: letters, digits, spaces, . _ ' -, up to 32.")
        with self._lock:
            badges = self._open_data()["badges"]
            if any(held["name"].lower() == name.lower() and not held.get("revoked") for held in badges.values()):
                raise OfficeError(f"{name} already has a badge. Revoke it first to issue a new one.", 409)
            token = f"nob_{secrets.token_urlsafe(32)}"
            badge_id = f"b_{secrets.token_hex(4)}"
            badges[badge_id] = {"name": name, "hash": badge_hash(token), "issued": now()}
            self._save()
            return self._shown(badge_id, badges[badge_id]), token

    def revoke(self, badge_id: str) -> dict:
        with self._lock:
            badges = self._open_data()["badges"]
            held = badges.get(badge_id)
            if held is None:
                raise OfficeError("No badge by that id.", 404)
            held["revoked"] = held.get("revoked") or now()
            self._save()
            return self._shown(badge_id, held)

    def badges(self) -> list[dict]:
        with self._lock:
            badges = self._open_data()["badges"]
            return [self._shown(badge_id, held) for badge_id, held in badges.items()]

    def holder(self, token: str | None) -> dict | None:
        """The badge a secret belongs to, if it is current. None for anything else."""
        if not token:
            return None
        hashed = badge_hash(token)
        with self._lock:
            badges = self._open_data()["badges"]
            for badge_id, held in badges.items():
                if secrets.compare_digest(held["hash"], hashed) and not held.get("revoked"):
                    held["seen"] = now()
                    return self._shown(badge_id, held)
        return None

    def member(self, numen: str) -> dict | None:
        """The badge a NUMEN account is linked to, if it is current."""
        with self._lock:
            for badge_id, held in self._open_data()["badges"].items():
                if held.get("accounts", {}).get("numen") == numen and not held.get("revoked"):
                    held["seen"] = now()
                    return self._shown(badge_id, held)
        return None

    def act(self, rule, *args, **kwargs):
        """Run one of the work rules on the open office, then save it, encrypted."""
        with self._lock:
            payload = self._open_data()
            try:
                result = rule(payload, *args, **kwargs)
            except work.WorkError as exc:
                raise OfficeError(str(exc), exc.status) from exc
            self._save()
            return result

    def names(self) -> dict:
        with self._lock:
            return self._open_data()["badges"]

    def door(self) -> dict:
        """What anyone may know: that the office exists, and whether its gate is open."""
        return {"kind": "office", "built": self.built, "open": self.is_open}

    @staticmethod
    def _shown(badge_id: str, held: dict) -> dict:
        shown = {"id": badge_id, "name": held["name"], "issued": held["issued"], "accounts": dict(held.get("accounts", {}))}
        for key in ("seen", "revoked"):
            if held.get(key):
                shown[key] = held[key]
        return shown


def link_numen(payload: dict, badge_id: str, account) -> dict:
    """Let a NUMEN account in as this badge's holder, with its pass. One account, one badge."""
    account = str(account or "").strip()
    if not NUMEN_RULE.fullmatch(account):
        raise work.WorkError("A NUMEN account is its id, such as n_33b8394034df.")
    held = payload["badges"].get(badge_id)
    if held is None:
        raise work.WorkError("No badge by that id.", 404)
    for other_id, other in payload["badges"].items():
        if other_id != badge_id and other.get("accounts", {}).get("numen") == account:
            raise work.WorkError(f"That account is already let in as {other['name']}.", 409)
    held.setdefault("accounts", {})["numen"] = account
    work.record(payload, None, f"let {held['name']} in with a NUMEN pass")
    return held


def unlink_numen(payload: dict, badge_id: str) -> dict:
    held = payload["badges"].get(badge_id)
    if held is None:
        raise work.WorkError("No badge by that id.", 404)
    if held.get("accounts", {}).pop("numen", None):
        work.record(payload, None, f"stopped {held['name']}'s NUMEN pass")
    return held
