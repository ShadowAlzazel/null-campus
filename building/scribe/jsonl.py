"""A book as a text file, one JSON object a line, added to at the end. Any editor or script reads it.

    {"record": "room:c_1", "value": {...}}      a record's latest value; the last one written counts
    {"gone": "room:c_1"}                        that record, and the lines under it, are no more
    {"topic": "room:c_1", "line": {...}}        something said

All of it is held in memory, so a building with a very long history is better off with SQLite.
"""

from __future__ import annotations

import json

from building.scribe.book import Book, damaged

STALE = 1000  # rows that no longer count, before the file is written out afresh


class Jsonl(Book):
    def __init__(self, path):
        self.path = path
        self._records: dict = {}
        self._lines: dict[str, list] = {}
        self._rows = 0
        try:
            text = path.read_text(encoding="utf-8") if path.exists() else ""
            *rows, cut = text.split("\n")
            for row in rows:
                self._take(json.loads(row))
        except (OSError, ValueError, LookupError, TypeError) as exc:
            raise damaged(path) from exc
        if cut or not path.exists():
            # The last write was cut short, by a power cut say. It was never answered, so it is left out.
            self._write_afresh()

    def _take(self, row: dict) -> None:
        if "record" in row:
            self._records[row["record"]] = row["value"]
        elif "gone" in row:
            self._records.pop(row["gone"], None)
            self._lines.pop(row["gone"], None)
        else:
            self._lines.setdefault(row["topic"], []).append(row["line"])
        self._rows += 1

    def _write_afresh(self) -> None:
        rows = [{"record": name, "value": value} for name, value in self._records.items()]
        rows += [{"topic": topic, "line": line} for topic, lines in self._lines.items() for line in lines]
        part = self.path.with_name(f"{self.path.name}.part.tmp")
        part.write_text(_text(rows), encoding="utf-8", newline="\n")
        part.replace(self.path)
        self._rows = len(rows)

    def records(self):
        return dict(self._records)

    def lines(self, topic, before=None):
        lines = self._lines.get(topic, [])
        end = len(lines) if before is None else next((at for at, line in enumerate(lines) if line["id"] == before), 0)
        return reversed(lines[:end])

    def write(self, changed, gone, said):
        rows = [{"gone": name} for name in gone]
        rows += [{"record": name, "value": value} for name, value in changed.items()]
        rows += [{"topic": topic, "line": line} for topic, line in said]
        with self.path.open("ab") as file:
            start = file.seek(0, 2)
            try:
                file.write(_text(rows).encode("utf-8"))
                file.flush()
            except OSError:
                # A full disk: take back the half that was written, so the next row starts on its own line.
                file.truncate(start)
                raise
        for row in rows:
            self._take(json.loads(json.dumps(row)))
        if self._rows - len(self._records) - sum(map(len, self._lines.values())) > STALE:
            self._write_afresh()


def _text(rows: list[dict]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
