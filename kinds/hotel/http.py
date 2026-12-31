"""Hotel process.

Browser routes are the window: /api/state, /api/enter, /api/colonies.
Network is MCP on /mcp, the hotel's one address. A guest enters the lobby there, is given a
hotel ID, and walks to rooms with go. A private room is refused here, on the hotel, not only at
the register.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from building import data, passes, pnp, relay, signin
from building.listen import BodyHandler, made_here
from building.mcp import is_short
from kinds.hotel import kept
from kinds.hotel.building import HOTEL, lobby_name, named_rooms, penthouse, timed_walk
from kinds.hotel.network import handle_hotel
from kinds.hotel.store import ColonyError, Store

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "window" / "dist"

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
}

STORE = Store(
    kept.find(data.folder(), os.environ.get("HOTEL_SCRIBE", "")),
    lobby_name=lobby_name(HOTEL.identity()["name"]),
    idle_seconds=float(os.environ.get("HOTEL_IDLE_MINUTES", "60")) * 60,
    seats_per_address=int(os.environ.get("HOTEL_SEATS_PER_ADDRESS", "3")),
    timed=timed_walk(),
    penthouse=penthouse(),
    rooms=named_rooms(),
)


class Handler(BodyHandler):
    max_body = 64_000

    def log_message(self, fmt: str, *args) -> None:
        return

    def do_OPTIONS(self) -> None:
        self._send(204, b"", "text/plain")

    def _parts(self) -> list[str]:
        return [part for part in urlparse(self.path).path.split("/") if part]

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/summary":
            # What every building answers: its kind, what it follows, its name and id, and its counts.
            self._json(200, HOTEL.summary())
            return
        if path == "/api/state":
            body = STORE.snapshot()
            body["hotel"] = HOTEL.identity()["name"]
            # Its id, so a register can tell that the building at this address is the one checking in.
            body["id"] = HOTEL.identity()["id"]
            self._json(200, body)
            return
        if path == "/api/plan":
            self._json(200, {"hotel": HOTEL.identity()["name"], "id": HOTEL.identity()["id"], **STORE.plan()})
            return
        if path == "/api/rooms":
            if not self._keeper():
                self._json(401, {"error": "The keeper has not unlocked this window."})
                return
            body = STORE.keeper()
            body["hotel"] = HOTEL.identity()["name"]
            self._json(200, body)
            return
        parts = self._parts()
        if len(parts) == 3 and parts[:2] == ["api", "colonies"]:
            self._colony(parts[2])
            return
        if len(parts) == 4 and parts[:2] == ["api", "colonies"] and parts[3] == "chat":
            before = (parse_qs(urlparse(self.path).query).get("before") or [""])[0]
            self._colony(parts[2], before)
            return
        if signin.is_about(parts):
            why = signin.why_cannot(HOTEL)
            self._json(404 if why else 200, {"error": why} if why else signin.about(HOTEL))
            return
        if parts == signin.DOOR and self._sent_to_sign_in(None):
            return
        if parts in (["mcp"], signin.DOOR):
            if "text/event-stream" in (self.headers.get("Accept") or ""):
                self.send_response(405)
                self.send_header("Allow", "POST, DELETE, OPTIONS")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._json(
                200,
                {
                    "hotel": HOTEL.identity()["name"],
                    "endpoint": "/" + "/".join(parts),
                    "speak": "POST JSON-RPC. initialize, tools/list, tools/call. Call floors, then go.",
                },
            )
            return
        if parts and parts[0] in ("api", "c", "mcp"):
            self._json(404, {"error": "Not found"})
            return
        self._file(path)

    def do_POST(self) -> None:
        parts = self._parts()
        try:
            body = self._body()
            if parts == ["api", "hotel"]:
                if not self._keeper():
                    raise ColonyError("Guests cannot open a room.", 401)
                if not isinstance(body, dict):
                    raise ColonyError("The body was not a JSON object.")
                record = HOTEL.rename(str(body.get("name") or ""))
                STORE.set_lobby_name(lobby_name(record["name"]))
                self._json(200, {"name": record["name"]})
                return
            if parts == ["api", "floors"]:
                if not self._keeper():
                    raise ColonyError("Guests cannot open a room.", 401)
                if not isinstance(body, dict):
                    raise ColonyError("The body was not a JSON object.")
                floor = STORE.add_floor(str(body.get("name") or ""))
                self._json(201, floor.public())
                return
            if len(parts) == 4 and parts[:2] == ["api", "floors"] and parts[3] == "name":
                if not self._keeper():
                    raise ColonyError("Guests cannot open a room.", 401)
                floor = STORE.rename_floor(parts[2], str(body.get("name", "")))
                self._json(200, floor.public())
                return
            if parts == ["api", "colonies"]:
                if not self._keeper():
                    raise ColonyError("Guests cannot open a room.", 401)
                if not isinstance(body, dict):
                    raise ColonyError("The body was not a JSON object.")
                colony = STORE.found(
                    str(body.get("name", "")),
                    str(body.get("intent", "")),
                    private=bool(body.get("private")),
                    capacity=body.get("capacity", 8),
                    floor_id=str(body.get("floor") or "") or None,
                )
                self._json(201, colony.public())
                return
            if parts == ["api", "enter"]:
                if not isinstance(body, dict):
                    raise ColonyError("The body was not a JSON object.")
                colony = STORE.by_key(str(body.get("key") or ""), address=self._caller())
                self._json(200, STORE.verified(colony.public() if self._keeper() else colony.inside()))
                return
            if len(parts) >= 3 and parts[:2] == ["api", "colonies"] and STORE.get(parts[2]).private:
                if not STORE.key_ok(STORE.get(parts[2]), self._presented_key(), address=self._caller()):
                    raise ColonyError("This room is occupied.", 401)
            if len(parts) >= 3 and parts[:2] == ["api", "colonies"] and not self._keeper():
                raise ColonyError("Guests cannot open a room.", 401)
            if len(parts) == 3 and parts[:2] == ["api", "colonies"]:
                colony = STORE.update(
                    parts[2],
                    name=str(body["name"]) if "name" in body else None,
                    intent=str(body["intent"]) if "intent" in body else None,
                    capacity=body.get("capacity"),
                )
                self._json(200, colony.public())
                return
            if len(parts) == 4 and parts[:2] == ["api", "colonies"] and parts[3] == "name":
                colony = STORE.rename(parts[2], str(body.get("name", "")))
                self._json(200, colony.public())
                return
            if len(parts) == 4 and parts[:2] == ["api", "colonies"] and parts[3] == "capacity":
                colony = STORE.set_capacity(parts[2], body.get("capacity", 8))
                self._json(200, colony.public())
                return
            if len(parts) == 4 and parts[:2] == ["api", "colonies"] and parts[3] == "key":
                if not isinstance(body, dict):
                    raise ColonyError("The body was not a JSON object.")
                colony = STORE.lock(parts[2], str(body.get("key") or ""))
                self._json(200, colony.public())
                return
            if len(parts) == 5 and parts[:2] == ["api", "colonies"] and parts[3] == "doors":
                colony = STORE.set_door(parts[2], parts[4], bool(body.get("open")))
                self._json(200, colony.public())
                return
            if len(parts) == 4 and parts[:2] == ["api", "colonies"] and parts[3] == "seats":
                _colony, seat = STORE.seat(
                    parts[2], str(body.get("name", "")), str(body.get("client", "other")), "window"
                )
                self._json(201, seat.public())
                return
            if len(parts) == 4 and parts[:2] == ["api", "colonies"] and parts[3] == "notes":
                note = STORE.leave_note(
                    parts[2], str(body.get("body", "")), str(body.get("by", "keeper")), guest=False
                )
                self._json(201, note.public())
                return
            if len(parts) == 4 and parts[:2] == ["api", "colonies"] and parts[3] == "chat":
                line = STORE.say(
                    parts[2],
                    str(body.get("body", "")),
                    str(body.get("by", "keeper")),
                    guest=False,
                    to=str(body.get("to") or ""),
                )
                self._json(201, line.public())
                return
            if len(parts) == 4 and parts[:2] == ["api", "colonies"] and parts[3] == "handoff":
                hand = STORE.set_handoff(
                    parts[2],
                    str(body.get("title", "")),
                    str(body.get("body", "")),
                    str(body.get("by", "keeper")),
                    guest=False,
                )
                self._json(200, hand.public())
                return
            if parts == signin.DOOR and self._sent_to_sign_in(body):
                return
            if parts in (["mcp"], signin.DOOR):
                self._mcp(body)
                return
        except ColonyError as exc:
            self._json(exc.status, {"error": str(exc)})
            return
        self._json(404, {"error": "Not found"})

    def do_DELETE(self) -> None:
        parts = self._parts()
        try:
            if parts == signin.DOOR and self._sent_to_sign_in(None):
                return
            if parts in (["mcp"], signin.DOOR):
                # The guest walks out, and their hotel ID is kept. But some apps close the connection after every
                # call: a guest sure to come back as themselves keeps their seat, until they go quiet.
                session = self.headers.get("Mcp-Session-Id")
                if session and not self._hotel_id() and not STORE.account_of(session):
                    STORE.leave(session)
                self._send(204, b"", "text/plain")
                return
            if len(parts) == 3 and parts[:2] == ["api", "floors"]:
                if not self._keeper():
                    raise ColonyError("Guests cannot open a room.", 401)
                STORE.remove_floor(parts[2])
                self._json(200, {"ok": True})
                return
            if len(parts) >= 3 and parts[:2] == ["api", "colonies"]:
                colony = STORE.get(parts[2])
                if not self._keeper():
                    raise ColonyError("Guests cannot open a room.", 401)
                if not STORE.key_ok(colony, self._presented_key(), address=self._caller()):
                    raise ColonyError("This room is occupied.", 401)
            if len(parts) == 3 and parts[:2] == ["api", "colonies"]:
                STORE.dissolve(parts[2])
                self._json(200, {"ok": True})
                return
            if len(parts) == 5 and parts[:2] == ["api", "colonies"] and parts[3] == "notes":
                colony = STORE.take_note(parts[2], parts[4])
                self._json(200, colony.public())
                return
            if len(parts) == 5 and parts[:2] == ["api", "colonies"] and parts[3] == "seats":
                colony = STORE.clear_seat(parts[2], parts[4])
                self._json(200, colony.public())
                return
            if len(parts) == 4 and parts[:2] == ["api", "colonies"] and parts[3] == "key":
                colony = STORE.unlock(parts[2])
                self._json(200, colony.public())
                return
            if len(parts) == 4 and parts[:2] == ["api", "colonies"] and parts[3] == "handoff":
                colony = STORE.clear_handoff(parts[2])
                self._json(200, colony.public())
                return
        except ColonyError as exc:
            self._json(exc.status, {"error": str(exc)})
            return
        self._json(404, {"error": "Not found"})

    def _caller(self) -> str:
        """Where a guest connects from: the register's signed word, a trusted proxy, or the connection."""
        return relay.visitor(self, HOTEL.identity().get("relay"), body=self.raw_body())

    def _hotel_id(self) -> str:
        query = parse_qs(urlparse(self.path).query)
        return (query.get("id") or [""])[0].strip()

    def _sent_to_sign_in(self, body) -> bool:
        """At the door for apps that sign in: answers whoever shows no good pass, and says whether it did."""
        why = signin.why_cannot(HOTEL)
        if why:
            self._json(404, {"error": why})
            return True
        try:
            passes.guest(self._bearer(), passes.places(HOTEL))
        except passes.PassError as exc:
            said = str(exc) if self._bearer() else "Sign in with your NUMEN to come in by this door. /mcp is open to anyone."
            asked = body.get("id") if isinstance(body, dict) else None
            self._json(401, {"jsonrpc": "2.0", "id": asked, "error": {"code": -32001, "message": said}},
                       asks=signin.asks(HOTEL, wrong=bool(self._bearer())))
            return True
        return False

    def _mcp(self, body: dict) -> None:
        session = self.headers.get("Mcp-Session-Id")
        presented = self._hotel_id()
        compact = is_short(self.path)

        address = self._caller()
        guest = None
        token = self._bearer()
        if passes.is_pass(token):
            try:
                guest = passes.guest(token, passes.places(HOTEL))
            except passes.PassError as exc:
                asked = body.get("id") if isinstance(body, dict) else None
                self._json(401, {"jsonrpc": "2.0", "id": asked, "error": {"code": -32001, "message": str(exc)}})
                return

        def mcp_handle_for(item, current):
            return handle_hotel(STORE, item, current, presented, address, compact, guest=guest)

        if isinstance(body, list):
            responses = []
            new_session = session
            for item in body:
                response, issued = mcp_handle_for(item, new_session or session)
                if issued:
                    new_session = issued
                if response is not None:
                    responses.append(response)
            if not responses:
                self._send(202, b"", "text/plain", session=new_session)
                return
            self._json(200, responses, session=new_session)
            return
        response, issued = mcp_handle_for(body, session)
        session_id = issued or session
        if response is None:
            self._send(202, b"", "text/plain", session=session_id)
            return
        accept = self.headers.get("Accept") or ""
        if "text/event-stream" in accept and "application/json" not in accept:
            data = json.dumps(response).encode("utf-8")
            body_bytes = b"event: message\ndata: " + data + b"\n\n"
            self._send(200, body_bytes, "text/event-stream", session=session_id)
            return
        self._json(200, response, session=session_id)

    def _keeper(self) -> bool:
        """The keeper is at this machine, on the hotel's own page, or holds the keeper key.

        Caddy and the register connect from this machine too, so coming from 127.0.0.1 is not
        enough: what they pass on carries forwarding headers, and is not the keeper.
        """
        if made_here(self):
            return True
        if pnp.on():
            # Under the P = NP switch, a key that crossed a network proves nothing: the keeper is here.
            return False
        key = (self.headers.get("X-Keeper-Key") or "").strip()
        return bool(key) and secrets.compare_digest(key, HOTEL.identity().get("keeper") or "")

    def _bearer(self) -> str:
        auth = self.headers.get("Authorization") or ""
        return auth[7:].strip() if auth.lower().startswith("bearer ") else ""

    def _presented_key(self) -> str:
        if self._bearer():
            return self._bearer()
        header = (self.headers.get("X-Colony-Key") or "").strip()
        if header:
            return header
        query = parse_qs(urlparse(self.path).query)
        return (query.get("key") or [""])[0].strip()

    def _colony(self, colony_id: str, before: str | None = None) -> None:
        """A room as whoever asks may see it, or with `before`, the chat that came before that line."""
        try:
            colony = STORE.get(colony_id)
            if not STORE.key_ok(colony, self._presented_key(), address=self._caller()):
                self._json(401, {"error": "This room is occupied."})
                return
        except ColonyError as exc:
            self._json(exc.status, {"error": str(exc)})
            return
        if before is not None:
            self._json(200, STORE.older_chat(colony_id, before, keeper=self._keeper()))
            return
        self._json(200, STORE.verified(colony.public() if self._keeper() else colony.inside()))

    def _body(self) -> dict:
        if self.body_too_large():
            raise ColonyError("That message is too large.", 413)
        raw = self.raw_body()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ColonyError("The body was not JSON.") from exc
        if isinstance(data, list):
            return data
        if not isinstance(data, dict):
            raise ColonyError("The body was not a JSON object.")
        return data

    def _file(self, path: str) -> None:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        if ".." in rel.split("/"):
            self._json(400, {"error": "Bad path"})
            return
        file = (DIST / rel).resolve()
        if not str(file).startswith(str(DIST.resolve())):
            self._json(400, {"error": "Bad path"})
            return
        if not file.is_file():
            file = DIST / "index.html"
        if not file.is_file():
            self._send(
                200,
                b"The hotel is up. Its window has not been built yet: cd window, npm ci, npm run build.",
                "text/plain; charset=utf-8",
            )
            return
        data = file.read_bytes()
        self._send(200, data, MIME.get(file.suffix, "application/octet-stream"))

    def _json(self, status: int, payload, session: str | None = None, asks: str | None = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", session=session, asks=asks)

    def _send(self, status: int, body: bytes, content_type: str, session: str | None = None, asks: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Mcp-Session-Id, Accept, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id, WWW-Authenticate")
        if asks:
            self.send_header("WWW-Authenticate", asks)
        if session:
            self.send_header("Mcp-Session-Id", session)
        self.end_headers()
        self.wfile.write(body)


def serve(host: str = "0.0.0.0", port: int | None = None) -> None:
    HOTEL.run(port)


def status() -> dict:
    """What the hotel says about itself when it checks in: seats taken, and floors."""
    return HOTEL.status()
