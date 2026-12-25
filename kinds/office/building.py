"""The office as a building: private, sealed until its gate opens on its own machine.

office.json holds the office's id, its name, the address Null Colony gave it, and its claims on that
address at each register: secrets that guard the listing, never what is inside. Everything else is
in the vault. It is listed; it is not opened.
"""

from __future__ import annotations

from building import Building, data

NAME = "The Office"


class Office(Building):
    kind = "office"
    trait = "office"
    label = "Office"
    default_name = NAME
    default_port = 9012
    id_prefix = "o"

    def __init__(self) -> None:
        super().__init__()
        self.store = None

    def status(self) -> dict:
        # It says only whether its gate is open. Nothing of what is inside.
        return {"open": self.store.is_open} if self.store is not None else {}

    def opened(self, port: int):
        from kinds.office.http import handler_for
        from kinds.office.store import Office as Vaulted

        self.store = Vaulted(data.path("office.vault"))
        print(f"{self.identity()['name']} is sealed. Open the gate on this machine: http://localhost:{port}/", flush=True)
        print(f"Kept in: {data.folder()}", flush=True)
        return handler_for(self.store, self)


OFFICE = Office()
