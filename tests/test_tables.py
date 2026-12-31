"""The guild, the exchange and the workshop keep their tables with the scribe: moved from the old file, and taken back."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from building.scribe import tables
from kinds.back import back
from kinds.exchange.store import TABLES as DESK
from kinds.exchange.store import Exchange
from kinds.guild.store import TABLES as BOARD
from kinds.guild.store import Guild


class TablesTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {"NULLCOLONY_DATA": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def guild(self, ending=""):
        return Guild(tables.find(self.folder, "guild_state", BOARD, ending))

    def old_guild(self):
        """guild_state.json as the guild before the scribe wrote it."""
        guild = Guild()
        poster, _token = guild.issue_poster("My Concierge")
        quest = guild.post(poster, "Draw the gate", "In ink.", "drawing", "B", 24, "race")
        guild.requests["r_1"] = {"title": "A map", "at": 1.5}
        guild.taking = False
        state = {"quests": guild.quests, "posters": guild.posters, "requests": guild.requests, "taking": False}
        (self.folder / "guild_state.json").write_text(json.dumps(state), encoding="utf-8")
        return poster, quest, json.loads(json.dumps(state))

    def test_the_old_file_moves_over_whole_and_is_left_alone(self):
        poster, quest, state = self.old_guild()
        before = (self.folder / "guild_state.json").read_bytes()
        guild = self.guild()
        self.assertEqual(guild.kept.state(), state)
        self.assertFalse(guild.taking)
        guild.revoke_poster(poster["id"])
        self.assertEqual((self.folder / "guild_state.json").read_bytes(), before)
        # The next start reads the book, not the old file again.
        self.assertIn("revoked", self.guild().posters[poster["id"]])

    def test_the_way_back_writes_what_changed_since_and_forward_again(self):
        poster, _quest, _state = self.old_guild()
        guild = self.guild()
        guild.revoke_poster(poster["id"])
        state = guild.kept.state()
        guild.kept.scribe.close()
        self.assertIn("is written", back("guild"))
        self.assertEqual(json.loads((self.folder / "guild_state.json").read_text(encoding="utf-8")), state)
        self.assertFalse((self.folder / "guild_state.db").exists())
        self.assertEqual(self.guild().kept.state(), state)
        self.assertIn("Nothing was changed", back("exchange"))

    def test_an_old_file_that_cannot_be_read_stops_the_start(self):
        for damage in ("{", "[]", '{"quests": []}'):
            (self.folder / "guild_state.json").write_text(damage, encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "Restore it from a backup"):
                self.guild()
            self.assertFalse((self.folder / "guild_state.db").exists())

    def test_the_exchange_writes_only_what_changed_and_keeps_it_in_any_format(self):
        for ending in ("db", "jsonl"):
            desk = Exchange(tables.find(self.folder, "exchange_state", DESK, ending))
            alo = desk.enter(None, "Alo")
            item = desk.post(alo, "problem", f"Bound the gaps in {ending}", "Stated exactly.")
            with mock.patch.object(desk.kept.scribe.book, "write", wraps=desk.kept.scribe.book.write) as write:
                desk.attempt(alo, item["id"], "note", "Known up to 100.")
            self.assertEqual({name for call in write.call_args_list for name in call.args[0]}, {f"items:{item['id']}", f"ids:{alo}"})
            state = desk.kept.state()
            desk.kept.scribe.close()
            again = Exchange(tables.find(self.folder, "exchange_state", DESK, ending))
            self.assertEqual((again.kept.state(), again.policy), (state, {"post": "anyone"}))
            again.kept.scribe.close()
        self.assertEqual(len(state["items"]), 2)


if __name__ == "__main__":
    unittest.main()
