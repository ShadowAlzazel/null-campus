"""Every format of the scribe, tried the same way, and a hotel's book: moved, read by page, and taken back."""

import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from building import backup, data, scribe
from kinds.hotel import http, kept
from kinds.hotel.store import CHAT_HELD, Store


class FolderCase(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)


class FormatTest(FolderCase):
    def each(self):
        for ending in scribe.FORMATS:
            with self.subTest(ending):
                yield self.folder / f"book{ending}"

    def test_what_is_written_is_read_again(self):
        for path in self.each():
            book = scribe.Scribe(path)
            book.save({"room:a": {"name": "Ā-Yú\u2028"}, "room:b": {"name": "B"}, "guest": [1, None]})
            for n in range(5):
                book.save(book.records(), [("room:a", {"id": f"m{n}", "body": f"{n}\nlines"}), ("room:b", {"id": f"m{n}", "body": "b"})])
            book.save({"room:b": {"name": "New"}, "room:a": {"name": "Ā-Yú\u2028"}})
            book.close()
            again = scribe.Scribe(path)
            self.assertEqual(again.records(), {"room:a": {"name": "Ā-Yú\u2028"}, "room:b": {"name": "New"}})
            self.assertEqual([line["id"] for line in again.lines("room:a")], ["m4", "m3", "m2", "m1", "m0"])
            self.assertEqual([line["body"] for line in again.lines("room:a", before="m2")], ["1\nlines", "0\nlines"])
            self.assertEqual(list(again.lines("room:a", before="nobody")), [])
            again.save({"room:b": {"name": "New"}})
            again.close()
            last = scribe.Scribe(path)
            self.assertEqual((list(last.lines("room:a")), len(list(last.lines("room:b")))), ([], 5))
            last.close()

    def test_any_format_copies_to_any_other(self):
        lines = [("room:a", {"id": f"m{n}", "body": str(n)}) for n in range(3)]
        for at, source in enumerate(self.each()):
            scribe.make(source, {"room:a": {"name": "A"}, "floors": []}, lines)
            for ending in scribe.FORMATS:
                target = self.folder / f"copy{at}{ending}"
                self.assertEqual(scribe.copy(source, target), (2, 3))
                book = scribe.open_book(target)
                self.assertEqual(book.records(), {"room:a": {"name": "A"}, "floors": []})
                self.assertEqual([("room:a", line) for line in book.lines("room:a")][::-1], lines)
                book.close()
                with self.assertRaisesRegex(scribe.ScribeError, "already there"):
                    scribe.copy(source, target)

    def test_a_damaged_book_is_refused_left_alone_and_never_backed_up(self):
        for path in self.each():
            for damage in (b"", b"not a book\nat all\n" * 40):
                if path.suffix == ".jsonl" and not damage:
                    continue  # An empty text file is an empty book.
                path.write_bytes(damage)
                with self.assertRaisesRegex(scribe.ScribeError, "Restore it from a backup"):
                    scribe.Scribe(path)
                self.assertEqual(path.read_bytes(), damage)
            with (TemporaryDirectory() as into, mock.patch.dict("os.environ", NULLCOLONY_DATA=str(self.folder)),
                  self.assertRaisesRegex(backup.BackupError, "is damaged")):
                backup.make(Path(into), backup.new_key())
            path.unlink()

    def test_a_row_cut_short_is_left_out_and_the_rest_is_kept(self):
        path = self.folder / "book.jsonl"
        scribe.make(path, {"a": 1})
        with path.open("a", encoding="utf-8") as file:
            file.write('{"record": "a", "val')
        book = scribe.Scribe(path)
        book.save({"a": 2})
        book.close()
        self.assertEqual(scribe.Scribe(path).records(), {"a": 2})

    def test_a_text_book_does_not_grow_with_every_change(self):
        path = self.folder / "book.jsonl"
        book = scribe.Scribe(path)
        for n in range(2500):
            book.save({"a": n})
        self.assertLess(len(path.read_text(encoding="utf-8").splitlines()), 1100)
        self.assertEqual(scribe.Scribe(path).records(), {"a": 2499})


class HotelBookTest(FolderCase):
    def hotel(self, ending=""):
        return Store(kept.find(self.folder, ending))

    def old(self, lines=40):
        """A state.json as the hotel before the scribe wrote it: a talk, a whisper, a seat, an occupied room."""
        store = Store(None)
        lobby = store.lobby_id()
        guest = store.found("Quiet", "Shut", private=True)
        for n in range(lines - 1):
            store.say(lobby, f"Line {n}.", "Alo", guest=False)
        store.seat(lobby, "Bee", "other", "window")
        store.say(lobby, "Only for Bee.", "Alo", guest=False, to="Bee")
        store.say(guest.id, "Behind the door.", "Alo", guest=False)
        store.leave_note(lobby, "A note.", "Alo", guest=False)
        store.set_handoff(lobby, "Night", "The lamp.", "Alo", guest=False)
        state = store.kept.state()
        data.write_json(self.folder / "state.json", state, indent=2)
        return lobby, state

    def test_state_json_moves_over_whole_and_is_left_alone(self):
        lobby, state = self.old()
        before = (self.folder / "state.json").read_bytes()
        store = self.hotel()
        self.assertEqual(store.kept.state(), state)
        self.assertEqual((self.folder / "state.json").read_bytes(), before)
        store.say(lobby, "Since then.", "Alo", guest=False)
        # The next start reads the book, not state.json again.
        self.assertEqual(self.hotel().get(lobby).chat[-1].body, "Since then.")

    def test_every_line_is_kept_and_read_a_page_at_a_time(self):
        store = self.hotel()
        lobby = store.lobby_id()
        store.seat(lobby, "Bee", "other", "window")
        for n in range(320):
            store.say(lobby, f"Line {n}.", "Alo", guest=False)
            if n % 4 == 0:
                store.say(lobby, f"Whisper {n}.", "Alo", guest=False, to="Bee")
        for hotel in (store, self.hotel()):
            self.assertEqual(len(hotel.get(lobby).chat), CHAT_HELD)
            shown = hotel.get(lobby).inside()
            read, more = shown["chat"], shown["older"]
            self.assertEqual(len(read), 50)
            while more:
                page = hotel.older_chat(lobby, read[0]["id"])
                read, more = page["chat"] + read, page["older"]
            self.assertEqual([line["body"] for line in read], [f"Line {n}." for n in range(320)])

    def test_a_room_taken_down_takes_its_chat_with_it(self):
        store = self.hotel()
        room = store.found("Study", "")
        store.say(room.id, "Gone soon.", "Alo", guest=False)
        store.dissolve(room.id)
        self.assertNotIn(b"Gone soon.", json.dumps(self.hotel().kept.state()).encode())
        self.assertEqual(list(store.kept.scribe.lines(f"room:{room.id}")), [])

    def test_another_format_is_a_setting_and_nothing_is_lost_either_way(self):
        lobby, state = self.old()
        for ending in ("", "jsonl", "db"):
            store = self.hotel(ending)
            self.assertEqual(store.kept.state(), state)
            store.say(lobby, f"In {ending}.", "Alo", guest=False)
            state = store.kept.state()
            store.kept.scribe.close()
        (self.folder / "hotel_state.jsonl").touch()
        with self.assertRaisesRegex(scribe.ScribeError, "are both in"):
            self.hotel()
        with self.assertRaisesRegex(scribe.ScribeError, "no format"):
            self.hotel("xml")

    def test_the_way_back_writes_what_was_said_since(self):
        lobby, _state = self.old()
        store = self.hotel()
        store.say(lobby, "Since then.", "Alo", guest=False)
        state = store.kept.state()
        store.kept.scribe.close()
        self.assertIn("is written", kept.back(self.folder))
        self.assertEqual(json.loads((self.folder / "state.json").read_text(encoding="utf-8")), state)
        self.assertFalse((self.folder / "hotel_state.db").exists())
        self.assertEqual(len(list(self.folder.glob("*.before-*"))), 2)
        # And forward again, from there.
        self.assertEqual(self.hotel().kept.state(), state)


class OlderChatDoorTest(FolderCase):
    def test_older_chat_is_for_whoever_may_look_into_the_room(self):
        store = Store(None)
        room, quiet = store.found("Study", ""), store.found("Quiet", "", private=True)
        store.seat(room.id, "Bee", "other", "window")
        for place in (room, quiet):
            for n in range(60):
                store.say(place.id, f"{place.name} {n}.", "Alo", guest=False)
        store.say(room.id, "Only for Bee.", "Alo", guest=False, to="Bee")
        last = store.say(room.id, "Last.", "Alo", guest=False, author="g_secret")
        server = ThreadingHTTPServer(("127.0.0.1", 0), http.Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def ask(place, before, key=""):
            url = f"http://127.0.0.1:{server.server_port}/api/colonies/{place.id}/chat?before={before}"
            headers = {"X-Forwarded-For": "203.0.113.9", **({"Authorization": f"Bearer {key}"} if key else {})}
            with urlopen(Request(url, headers=headers)) as answer:
                return json.load(answer)

        with mock.patch.object(http, "STORE", store):
            page = ask(room, last.id)
            self.assertEqual([line["body"] for line in page["chat"]], [f"Study {n}." for n in range(10, 60)])
            self.assertTrue(page["older"])
            self.assertNotIn("author", json.dumps(page))
            with urlopen(f"http://127.0.0.1:{server.server_port}/api/colonies/{room.id}/chat?before={last.id}") as answer:
                keeper = json.load(answer)["chat"]
            self.assertEqual((keeper[-1]["body"], keeper[-1]["to"], len(keeper)), ("Only for Bee.", "Bee", 50))
            self.assertEqual(ask(room, quiet.chat[-1].id), {"chat": [], "older": False})
            with self.assertRaises(HTTPError) as refused:
                ask(quiet, quiet.chat[-1].id)
            self.assertEqual(refused.exception.code, 401)
            self.assertEqual(len(ask(quiet, quiet.chat[-1].id, quiet.key)["chat"]), 50)
