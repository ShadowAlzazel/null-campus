"""Backups: everything kept goes in, nobody reads it without the key, and it comes back whole."""

import base64
import json
import os
import sqlite3
import subprocess
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import backup as command
from building import backup
from building.backup import BackupError
from connectors import turso
from kinds.hotel import kept
from kinds.hotel.building import HOTEL
from kinds.hotel.store import Store

ROOT = Path(__file__).resolve().parents[1]
START = datetime(2026, 1, 1, tzinfo=timezone.utc)
SCHEMA = """
CREATE TABLE guarded (id INTEGER PRIMARY KEY, words TEXT, size REAL, raw BLOB);
CREATE INDEX by_words ON guarded (words);
CREATE TRIGGER no_more BEFORE INSERT ON guarded WHEN NEW.id < 1000 BEGIN SELECT RAISE(ABORT, 'no'); END;
CREATE TABLE "odd ""name" (a TEXT PRIMARY KEY) WITHOUT ROWID;
"""


class FakeTurso(BaseHTTPRequestHandler):
    """Turso's /v2/pipeline over a SQLite database, for one reader."""

    def log_message(self, *_args):
        return

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["requests"][0]
        self.server.tokens.add(self.headers.get("Authorization"))
        self.server.asked.append(asked.get("stmt", {}).get("sql", asked["type"]))
        response = {"type": asked["type"]}
        if asked["type"] == "execute" and not asked["stmt"]["sql"].startswith("BEGIN"):
            rows = self.server.db.execute(asked["stmt"]["sql"]).fetchall()
            response["result"] = {"rows": [[self.cell(value) for value in row] for row in rows]}
        else:
            response["result"] = {"rows": []}
        body = json.dumps({"baton": "b", "base_url": None, "results": [{"type": "ok", "response": response}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    @staticmethod
    def cell(value):
        if value is None:
            return {"type": "null"}
        if isinstance(value, bytes):
            return {"type": "blob", "base64": base64.b64encode(value).decode().rstrip("=")}
        kind = {int: "integer", float: "float", str: "text"}[type(value)]
        return {"type": kind, "value": str(value) if kind == "integer" else value}


class BackupCase(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.kept, self.into = self.home / "kept", self.home / "elsewhere"
        self.kept.mkdir()
        self.into.mkdir()
        settings = {"NULLCOLONY_DATA": str(self.kept), "NULLCOLONY_BACKUP_FOLDER": str(self.into)}
        patched = mock.patch.dict(os.environ, settings)
        patched.start()
        self.addCleanup(patched.stop)
        self.key = backup.new_key()
        self.store = Store(self.kept / "hotel_state.db")
        self.room = self.store.found("Garden", "Two lilies.")

    def turso(self, rows=450):
        """A Turso with one guarded table of `rows` rows. Returns the server and its address."""
        db = sqlite3.connect(":memory:", check_same_thread=False)
        self.addCleanup(db.close)
        db.executescript(SCHEMA.split("CREATE TRIGGER")[0])
        db.executemany("INSERT INTO guarded VALUES (?, ?, ?, ?)", [(n, f"日本 {n}", n / 4, bytes([n % 256])) for n in range(1, rows + 1)])
        db.executescript("CREATE TRIGGER" + SCHEMA.split("CREATE TRIGGER")[1])
        db.execute("""INSERT INTO "odd ""name" VALUES ('1'), ('2')""")
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeTurso)
        server.db, server.tokens, server.asked = db, set(), []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server, f"http://127.0.0.1:{server.server_port}"


class ArchiveTest(BackupCase):
    def test_a_restored_hotel_is_the_same_hotel(self):
        (self.kept / "pads").mkdir()
        (self.kept / "pads" / "one.pad").write_bytes(bytes(range(256)))
        made = backup.make(self.into, self.key)
        out = self.home / "out"
        backup.restore(made, self.key, out)
        self.assertEqual((out / "kept" / "pads" / "one.pad").read_bytes(), bytes(range(256)))
        self.assertEqual(Store(out / "kept" / "hotel_state.db").kept.state(), self.store.kept.state())

    def test_a_backup_shows_nothing_without_its_key(self):
        made = backup.make(self.into, self.key)
        self.assertNotIn(b"Garden", made.read_bytes())
        self.assertNotIn(b"hotel_state", made.read_bytes())
        with self.assertRaisesRegex(BackupError, "does not open"):
            backup.check(made, backup.new_key())

    def test_one_changed_byte_is_noticed(self):
        made = backup.make(self.into, self.key)
        content = bytearray(made.read_bytes())
        content[len(content) // 2] ^= 1
        made.write_bytes(content)
        with self.assertRaisesRegex(BackupError, "does not open"):
            backup.check(made, self.key)

    def test_a_damaged_file_never_becomes_the_newest_backup(self):
        good = backup.make(self.into, self.key, at=START)
        (self.kept / "state.json").write_text('{"floors": [', encoding="utf-8")
        with self.assertRaisesRegex(BackupError, "state.json is damaged"):
            backup.make(self.into, self.key, keep=1)
        with self.assertRaisesRegex(BackupError, "register.db is damaged"):
            (self.kept / "state.json").unlink()
            backup.make(self.into, self.key, {"register": b"not a database, though it is long enough to look like one" * 20})
        self.assertEqual(list(self.into.iterdir()), [good])
        self.assertEqual(backup.last_good(), START.isoformat())

    def test_only_its_own_oldest_files_are_let_go(self):
        mine = self.into / "holiday.backup"
        mine.write_text("photos", encoding="utf-8")
        made = [backup.make(self.into, self.key, at=START + timedelta(days=day), keep=2) for day in range(4)]
        self.assertEqual(backup.backups(self.into), made[2:])
        self.assertTrue(mine.exists())

    def test_where_a_backup_cannot_go(self):
        inside = self.kept / "backups"
        inside.mkdir()
        for folder, said in ((inside, "inside the data folder"), (self.home / "unplugged", "There is no folder")):
            with self.assertRaisesRegex(BackupError, said):
                backup.make(folder, self.key)
        made = backup.make(self.into, self.key)
        with self.assertRaisesRegex(BackupError, "not empty"):
            backup.restore(made, self.key, self.kept)

    def test_the_summary_says_when_the_last_good_one_was_made(self):
        self.addCleanup(HOTEL.forget)
        HOTEL.forget()
        with mock.patch.object(type(HOTEL), "status", return_value={}):
            self.assertNotIn("backed_up", HOTEL.summary())
            backup.make(self.into, self.key, at=START)
            self.assertEqual(HOTEL.summary()["backed_up"], START.isoformat())


class DamagedHotelTest(BackupCase):
    def test_a_damaged_hotel_is_refused_and_left_as_it_is(self):
        damaged = '{"floors": ['
        for name in ("hotel_state.db", "state.json"):
            (self.kept / name).write_text(damaged, encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "Restore it from a backup"):
                Store(kept.find(self.kept))
            self.assertEqual((self.kept / name).read_text(encoding="utf-8"), damaged)
            (self.kept / name).unlink()


class TursoTest(BackupCase):
    def test_a_database_is_copied_whole_in_one_transaction(self):
        server, url = self.turso()
        counts = turso.copy(url, "reader", self.home / "copy.db")
        self.assertEqual(counts, {"guarded": 450, 'odd "name': 2})
        self.assertEqual((server.tokens, server.asked[0], server.asked[-1]), ({"Bearer reader"}, "BEGIN TRANSACTION READONLY", "close"))
        copy = sqlite3.connect(self.home / "copy.db")
        self.addCleanup(copy.close)
        for table in ("guarded", '"odd ""name"'):
            ask = f"SELECT * FROM {table} ORDER BY 1"
            self.assertEqual(copy.execute(ask).fetchall(), server.db.execute(ask).fetchall())
        with self.assertRaisesRegex(sqlite3.IntegrityError, "no"):
            copy.execute("INSERT INTO guarded VALUES (500, '', 0, NULL)")
        self.assertEqual(copy.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_an_address_that_does_not_answer_is_a_plain_refusal(self):
        with self.assertRaisesRegex(turso.TursoError, "Turso did not answer"):
            turso.copy("http://127.0.0.1:9", "", self.home / "copy.db")


class CommandTest(BackupCase):
    def run_it(self, *args, **settings):
        env = {**os.environ, "NULLCOLONY_CONFIG": str(self.home / "colony.toml"), command.KEY: self.key, **settings}
        return subprocess.run([sys.executable, "backup.py", *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)

    def test_make_check_and_restore_from_the_shell(self):
        _server, url = self.turso(rows=3)
        secret = {"REGISTER_TURSO_URL": url, "REGISTER_TURSO_TOKEN": "secret-token"}
        made = self.run_it("make", **secret)
        self.assertEqual(made.returncode, 0, made.stderr)
        self.assertIn("Copied the register database: 5 rows in 2 tables.", made.stdout)
        checked = self.run_it("check")
        self.assertIn("databases/register.db", checked.stdout)
        out = self.home / "out"
        self.assertEqual(self.run_it("restore", str(backup.backups(self.into)[0]), str(out)).returncode, 0)
        for file in (file for file in out.rglob("*") if file.is_file()):
            for hidden in (self.key, "secret-token"):
                self.assertNotIn(hidden.encode(), file.read_bytes())
        self.assertNotIn("secret-token", made.stdout + made.stderr)

    def test_a_database_that_cannot_be_read_stops_the_backup(self):
        made = self.run_it("make", REGISTER_TURSO_URL="http://127.0.0.1:9")
        self.assertEqual(made.returncode, 1)
        self.assertIn("The register database was not copied", made.stderr)
        self.assertEqual(backup.backups(self.into), [])

    def test_it_is_due_once_a_day(self):
        self.assertTrue(command.due(START))
        backup.make(self.into, self.key, at=START)
        self.assertEqual([command.due(START + timedelta(hours=hours)) for hours in (1, 23, 24)], [False, False, True])

    def test_a_key_is_made_once_and_never_replaced(self):
        with mock.patch.object(command, "SECRETS", self.home / "backup.env"), mock.patch("builtins.print"):
            command.new_key()
            first = command.secrets()[command.KEY]
            self.assertTrue(backup.make(self.into, first).exists())
            with self.assertRaisesRegex(BackupError, "already here"):
                command.new_key()
            self.assertEqual(command.secrets()[command.KEY], first)


if __name__ == "__main__":
    unittest.main()
