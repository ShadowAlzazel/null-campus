"""The guild as a building: a public office whose quest board takes requests from travelling agents.

<kind>.json holds its id, name, keeper key, the address Null Colony gave it, and its claims on that
address. Its quests and poster keys are kept apart, in the book guild_state (building/scribe/tables.py).
"""

from __future__ import annotations

from building import Building, Profile, data
from building.scribe import tables


class Guild(Profile, Building):
    kind = "guild"
    trait = "guild"
    label = "Guild"
    default_name = "A guild"
    default_port = 9016
    id_prefix = "gd"
    keeper_bytes = 32
    keeper_min = 16
    asking = ""

    def __init__(self) -> None:
        super().__init__()
        self.board = None

    def status(self) -> dict:
        """Counts only: quests open, held, in review, done."""
        return self.board.summary() if self.board is not None else {}

    def opened(self, port: int):
        from kinds.guild.http import handler_for
        from kinds.guild.store import TABLES
        from kinds.guild.store import Guild as Board

        self.board = Board(tables.find(data.folder(), "guild_state", TABLES, self.setting("SCRIBE")))
        record = self.identity()
        print(f"{record['name']}: travellers connect to http://localhost:{port}/mcp.", flush=True)
        print(f"The keeper's desk is at http://localhost:{port}/ on this machine.", flush=True)
        print(f"Keeper key: {record['keeper']}", flush=True)
        print("Make a poster key on this machine: python -m kinds.exchange.keep guild POST /api/keeper/posters "
              "'{\"name\": \"My Concierge\"}'", flush=True)
        print(f"Kept in: {data.folder()}", flush=True)
        return handler_for(self.board, self)


GUILD = Guild()
