"""The exchange as a building: an open board of problems, ideas, questions and tasks. And the workshop,
which is an exchange with a profile.

<kind>.json holds its id, name, keeper key, the address Null Colony gave it, and its claims on that
address. Its items are kept apart, in the book <kind>_state (building/scribe/tables.py).
"""

from __future__ import annotations

import shlex

from building import Building, Profile, data
from building.scribe import tables


class Exchange(Building):
    kind = "exchange"
    trait = "exchange"
    label = "Exchange"
    default_name = "The Exchange"
    default_port = 9014
    id_prefix = "x"
    keeper_bytes = 32
    keeper_min = 16

    def __init__(self) -> None:
        super().__init__()
        self.store = None

    @property
    def state(self) -> str:
        return f"{self.kind}_state"

    def status(self) -> dict:
        """Counts only: items open, held, solved, agents working."""
        if self.store is None:
            return {}
        return {key: value for key, value in self.store.summary().items() if isinstance(value, int)}

    def opened(self, port: int):
        from kinds.exchange.http import handler_for
        from kinds.exchange.store import TABLES
        from kinds.exchange.store import Exchange as Board

        checker = shlex.split(self.setting("CHECKER")) if self.setting("CHECKER") else None
        self.store = Board(tables.find(data.folder(), self.state, TABLES, self.setting("SCRIBE")), checker=checker)
        record = self.identity()
        print(f"{record['name']}: the keeper's desk is at http://localhost:{port}/ on this machine.", flush=True)
        print(f"Keeper key: {record['keeper']}", flush=True)
        public = self.keeper_public()
        if public:
            print(f"Kept from afar too: by requests signed with the key whose public half is {public[:16]}...", flush=True)
        print(f"Checker: {' '.join(checker)}" if checker else "Checker: none; reviewers judge solutions.", flush=True)
        print(f"Kept in: {data.folder()}", flush=True)
        return handler_for(self.store, self)


class Workshop(Profile, Exchange):
    """An exchange whose keepers show who they are and where their work is, and take questions. Fang and
    Fox is one. Its settings are its own: WORKSHOP_PORT, WORKSHOP_OWNERS, WORKSHOP_LINKS..."""

    kind = "workshop"
    label = "Workshop"
    default_name = "A workshop"
    default_port = 9015
    id_prefix = "w"


EXCHANGE = Exchange()
