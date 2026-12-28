"""Building: what every building in the colony does, the same way.

The pipeline, for every kind:

    settings  -> <PREFIX>_PORT, <PREFIX>_PUBLIC_URL, <PREFIX>_LISTED ... (the prefix is the kind)
    identity  -> <kind>.json in the data folder: id, name, keeper key, address, claims, relay secret
    open      -> the trait's own state, and the handler for its requests (each kind writes this)
    check in  -> with every register, saying its kind, what it follows, and a small status
    listen    -> on this machine only (Caddy is the one door), or a container's private network

A kind is a subclass. A trait is a class it inherits: what a building follows is read from its
ancestry, so declaring the classes is the declaration.
"""

from __future__ import annotations

import json
import os
import secrets
import threading

from building import backup, data, passes, pnp, relay
from building.checkin import CheckIn
from building.listen import keep_log, open_to_all
from building.listen import serve as listen

NAME_LIMIT = 48


class Building:
    kind = "building"
    label = "Building"
    default_name = "A building"
    default_port = 9000
    id_prefix = "b"
    keeper_bytes = 0  # a keeper key of this many random bytes, or none
    keeper_min = 8  # a kept keeper key shorter than this is replaced
    always_local = True  # listens on this machine only, even with NULLCOLONY_LISTEN=all
    trait: str | None = None  # set by a trait class: the guideline it brings

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._record: dict | None = None

    # What it follows, from what it inherits.
    @classmethod
    def follows(cls) -> list[str]:
        found: list[str] = []
        for klass in reversed(cls.__mro__):
            trait = klass.__dict__.get("trait")
            if trait and trait not in found:
                found.append(trait)
        return found

    # Settings: the kind's prefix. A workshop reads WORKSHOP_PORT, an exchange EXCHANGE_PORT.
    @property
    def prefix(self) -> str:
        return self.kind.upper()

    def setting(self, name: str, default: str | None = None) -> str | None:
        return os.environ.get(f"{self.prefix}_{name}") or default

    def port(self) -> int:
        return int(self.setting("PORT") or self.default_port)

    # Identity: read once, written only when it changes, whole.
    @property
    def kept(self) -> str:
        return f"{self.kind}.json"

    def _load(self) -> dict:
        target = data.path(self.kept)
        current: dict = {}
        if target.exists():
            try:
                current = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                # Never start as a new building over one that exists: its address and claims are in it.
                raise RuntimeError(
                    f"{target} cannot be read. It holds the {self.kind}'s ID, address and claims. "
                    f"Fix or restore it rather than start as a new {self.kind}."
                ) from exc
        record = self.fresh(dict(current))
        if record != current:
            data.write_json(target, record)
        return record

    def fresh(self, record: dict) -> dict:
        """Fill in what a new building lacks: an id, a name, a keeper key. A kept value is never replaced."""
        if not isinstance(record.get("id"), str) or len(record["id"]) < 4:
            record["id"] = f"{self.id_prefix}_{secrets.token_hex(4)}"
        record["name"] = str(record.get("name") or self.setting("NAME") or self.default_name)[:NAME_LIMIT]
        if self.keeper_bytes and (not isinstance(record.get("keeper"), str) or len(record["keeper"]) < self.keeper_min):
            record["keeper"] = secrets.token_hex(self.keeper_bytes)
        return record

    def identity(self) -> dict:
        with self._lock:
            if self._record is None:
                self._record = self._load()
            return dict(self._record)

    def keep(self, **changes) -> dict:
        with self._lock:
            if self._record is None:
                self._record = self._load()
            if all(self._record.get(key) == value for key, value in changes.items()):
                return dict(self._record)
            self._record = {**self._record, **changes}
            data.write_json(data.path(self.kept), self._record)
            return dict(self._record)

    def forget(self) -> None:
        """Read the identity file again next time (after the data folder changes)."""
        with self._lock:
            self._record = None

    # What it tells: the summary any page may read, and what an arriving agent is told.
    def status(self) -> dict:
        """A small status for check-ins and the summary: counts, never contents."""
        return {}

    def described(self) -> dict:
        """What traits add to the summary, such as a profile."""
        return {}

    def summary(self) -> dict:
        record = self.identity()
        backed_up = backup.last_good()
        return {"kind": self.kind, "follows": self.follows(), "name": record["name"], "id": record["id"],
                **self.status(), **self.described(), **({"backed_up": backed_up} if backed_up else {})}

    def told(self) -> str:
        """What traits add to the instructions an arriving agent reads."""
        return ""

    def keeper_public(self) -> str | None:
        """The public half of the keeper's own key (<PREFIX>_KEEPER_PUBLIC), when the keeper keeps this
        building from afar. Checked at start: a typo stops the building rather than lock its keeper out."""
        public = self.setting("KEEPER_PUBLIC")
        if not public:
            return None
        from building import keychain

        try:
            return keychain.check_public(public)
        except (keychain.KeychainError, ValueError) as exc:
            raise RuntimeError(f"{self.prefix}_KEEPER_PUBLIC is not a keeper's public half: {exc}") from exc

    def keeper_signed(self, handler) -> bool:
        """A keeper request signed with the keeper's own key: from anywhere, over HTTPS. Never under the
        P = NP switch, and only for a building given a public half."""
        from building import keychain

        return keychain.verified(self.keeper_public(), self.identity()["id"], handler)

    def tools(self) -> list[dict]:
        """MCP tools traits add, beside the kind's own."""
        return []

    def calls(self) -> dict:
        """The functions behind those tools: name -> function(arguments) -> {"said": ..., ...}."""
        return {}

    # The pipeline.
    def opened(self, port: int):
        """Make the kind's own state, print what the keeper needs, and return the request handler."""
        raise NotImplementedError

    def check_in(self, port: int) -> CheckIn:
        found = CheckIn(
            self.label, self.kind, self.identity, self.keep,
            local_reach=self.setting("REACH") or f"http://127.0.0.1:{port}",
            public_url=self.setting("PUBLIC_URL"),
            pads=pnp.pads(data.folder()),
            status=self.status,
            follows=self.follows(),
        )
        found.start()
        return found

    def run(self, port: int | None = None) -> None:
        chosen = self.port() if port is None else int(port)
        handler = self.opened(chosen)
        public_url = self.setting("PUBLIC_URL")
        for note in (passes.warn_if_unpinned(public_url), relay.warn_if_all_look_alike(public_url)):
            if note:
                print(note, flush=True)
        keep_log(data.path(f"{self.kind}.log"))
        self.check_in(chosen)
        listen(chosen, handler, self.label, local=self.always_local or not open_to_all())
