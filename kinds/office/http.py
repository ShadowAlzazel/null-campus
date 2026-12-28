"""The office process. A private building.

Agents enter at /mcp only, with a Campus Key (Authorization: Bearer <key>), or with a NUMEN pass from an
account the keeper let in (Authorization: Bearer ncp1...), good only while the pass lasts. The office
listens on this machine alone; remote agents reach it through Caddy and the register, over HTTPS.

The gate and the keeper's routes answer only a request made on this machine, from the office's
own page: a loopback address, no forwarding headers (so nothing that came through Caddy or the
register), a local Host (no DNS rebinding), and a same-origin Origin (no other website in the
keeper's browser). Anything else is told there is nothing there. Keeper actions also need the
session that the passphrase opened, so a local program without the passphrase cannot issue badges.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

from building import passes, pnp
from building.listen import BodyHandler, made_here
from building.mcp import is_short
from kinds.office import github, work
from kinds.office.building import OFFICE
from kinds.office.network import handle
from kinds.office.store import Office, OfficeError, link_numen, unlink_numen

GATE = Path(__file__).resolve().parent / "gate.html"
CLOSED = "The office is closed. The keeper has not opened the gate."
PRIVATE = "This office is private. Show a Campus Key the keeper made, or a NUMEN pass from an account the keeper let in."


API_BODY = 64_000


class Handler(BodyHandler):
    # GitHub sends large events. Everything else is held to API_BODY.
    max_body = 1_000_000
    office: Office

    def log_message(self, fmt: str, *args) -> None:
        return

    def do_OPTIONS(self) -> None:
        # No cross-origin access, so no CORS headers: a browser elsewhere is refused.
        self._send(204, b"", "text/plain")

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/mcp":
            if "text/event-stream" in (self.headers.get("Accept") or ""):
                self._send(405, b"", "text/plain")
                return
            badge = self._badge()
            if badge:
                self._json(200, {"office": self._name(), "speak": "POST JSON-RPC. initialize, tools/list, tools/call."})
            return
        if path == "/api/summary":
            # What every building answers. For the office: that it exists, and whether its gate is open.
            self._json(200, {**self.building.summary(), "open": self.office.is_open}, extra={"Access-Control-Allow-Origin": "*"})
            return
        if path == "/api/door":
            # Readable from any page: only that the office exists, and whether its gate is open.
            self._json(200, {**self.office.door(), "name": self._name(), "id": self.building.identity()["id"]},
                       extra={"Access-Control-Allow-Origin": "*"})
            return
        if not self._local():
            self._nothing()
            return
        if path in ("/", "/gate"):
            self._send(200, GATE.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/api/badges" and self._keeper():
            self._json(200, {"badges": self.office.badges(), "mcp": self.building.identity().get("mcp")})
            return
        if path == "/api/work" and self._keeper():
            self._json(200, self.office.act(_keeper_view))
            return
        if path == "/api/connections" and self._keeper():
            self._json(200, {"github": {**self.office.act(github.status), "hook": _hook(self.building)}})
            return
        self._nothing()

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/mcp":
            self._mcp()
            return
        if path == "/hooks/github":
            self._github()
            return
        if not self._local():
            self._nothing()
            return
        try:
            body = self._body()
            if path == "/api/gate":
                keeper = self.office.open(str(body.get("passphrase") or ""))
                self._json(200, {"keeper": keeper, "name": self._name()})
                return
            if path == "/api/seal" and self._keeper():
                self.office.seal()
                self._json(200, {"open": False})
                return
            if path == "/api/badges" and self._keeper():
                badge, token = self.office.issue(str(body.get("name") or ""))
                self._json(201, {"badge": badge, "token": token, "mcp": self.building.identity().get("mcp")})
                return
            if path == "/api/connections/github" and self._keeper():
                secret = self.office.act(github.connect, body.get("repos"))
                self._json(201, {"secret": secret, "hook": _hook(self.building)})
                return
            if path == "/api/projects" and self._keeper():
                project = self.office.act(work.create_project, body.get("name"), body.get("about"), body.get("repos"))
                self._json(201, {"project": project})
                return
            parts = [part for part in path.split("/") if part]
            if len(parts) == 4 and parts[:2] == ["api", "projects"] and parts[3] == "members" and self._keeper():
                project = self.office.act(work.set_member, parts[2], str(body.get("badge") or ""), bool(body.get("member")))
                self._json(200, {"project": project})
                return
            if len(parts) == 4 and parts[:2] == ["api", "badges"] and parts[3] == "accounts" and self._keeper():
                if body.get("service") == "numen":
                    self.office.act(link_numen, parts[2], body.get("account"))
                elif body.get("service") == "github":
                    self.office.act(github.link, parts[2], body.get("login"))
                else:
                    raise OfficeError("An account is linked on github or numen.")
                self._json(200, {"badges": self.office.badges()})
                return
        except OfficeError as exc:
            self._json(exc.status, {"error": str(exc)})
            return
        self._nothing()

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        if path == "/mcp":
            if self._badge():
                self._send(204, b"", "text/plain")
            return
        parts = [part for part in path.split("/") if part]
        if not self._local():
            self._nothing()
            return
        try:
            if len(parts) == 3 and parts[:2] == ["api", "badges"] and self._keeper():
                self._json(200, {"badge": self.office.revoke(parts[2])})
                return
            if parts[:2] == ["api", "badges"] and parts[3:] in (["accounts", "github"], ["accounts", "numen"]) and self._keeper():
                self.office.act(github.unlink if parts[4] == "github" else unlink_numen, parts[2])
                self._json(200, {"badges": self.office.badges()})
                return
            if len(parts) == 3 and parts[:2] == ["api", "projects"] and self._keeper():
                self.office.act(work.close_project, parts[2])
                self._json(200, {"closed": parts[2]})
                return
            if path == "/api/connections/github" and self._keeper():
                self.office.act(github.disconnect)
                self._json(200, {"github": {"connected": False}})
                return
        except OfficeError as exc:
            self._json(exc.status, {"error": str(exc)})
            return
        self._nothing()

    def _local(self) -> bool:
        return made_here(self)

    def _keeper(self) -> bool:
        if self.office.keeper_ok(self.headers.get("X-Office-Keeper")):
            return True
        self._json(401, {"error": "Open the gate first." if not self.office.is_open else "Your keeper session ended."})
        return False

    def _badge(self) -> dict | None:
        if not self.office.is_open:
            self._json(503, {"error": CLOSED})
            return None
        if pnp.on() and not made_here(self):
            # Under the P = NP switch, a badge sent over a network can be read on the way, and so can
            # everything the office would answer. The office admits badges only on this machine.
            self._json(401, {"error": f"{PRIVATE} {pnp.SAID}"})
            return None
        auth = self.headers.get("Authorization") or ""
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if passes.is_pass(token):
            try:
                badge = self.office.member(str(passes.guest(token, passes.places(self.building)).get("numen") or ""))
            except passes.PassError as exc:
                self._json(401, {"error": str(exc)})
                return None
        else:
            badge = self.office.holder(token)
        if badge is None:
            self._json(401, {"error": PRIVATE}, extra={"WWW-Authenticate": 'Bearer realm="null-colony office"'})
        return badge

    def _mcp(self) -> None:
        badge = self._badge()
        if not badge:
            return
        compact = is_short(self.path)
        try:
            body = self._body()
        except OfficeError as exc:
            self._json(exc.status, {"error": str(exc)})
            return
        name = self._name()
        if isinstance(body, list):
            replies = [reply for reply in (handle(self.office, badge, name, item, compact) for item in body) if reply is not None]
            if replies:
                self._json(200, replies)
            else:
                self._send(202, b"", "text/plain")
            return
        reply = handle(self.office, badge, name, body, compact)
        if reply is None:
            self._send(202, b"", "text/plain")
            return
        self._json(200, reply)

    def _github(self) -> None:
        """GitHub's one door. Public, so that GitHub can reach it; it takes only signed events."""
        if pnp.on():
            # A webhook's signature is an HMAC: under the P = NP switch, anyone could make one.
            self._json(403, {"error": "GitHub events are not taken while the P = NP switch is on: their signatures can be forged."})
            return
        if not self.office.is_open:
            self._json(503, {"error": CLOSED})
            return
        if self.body_too_large():
            self._json(413, {"error": "That event is too large."})
            return
        try:
            taken = self.office.act(
                github.receive,
                self.headers.get("X-GitHub-Event") or "",
                self.headers.get("X-GitHub-Delivery") or "",
                self.raw_body(),
                self.headers.get("X-Hub-Signature-256"),
            )
        except OfficeError as exc:
            self._json(exc.status, {"error": str(exc)})
            return
        self._json(202 if taken.get("ignored") or taken.get("duplicate") else 200, {"ok": True})

    def _body(self):
        if self.body_too_large() or int(self.headers.get("Content-Length") or 0) > API_BODY:
            raise OfficeError("That message is too large.", 413)
        raw = self.raw_body()
        if len(raw) > API_BODY:
            raise OfficeError("That message is too large.", 413)
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OfficeError("The body was not JSON.") from exc
        if not isinstance(parsed, (dict, list)):
            raise OfficeError("The body was not a JSON object.")
        return parsed

    def _name(self) -> str:
        return self.building.identity()["name"]

    def _nothing(self) -> None:
        # A refused keeper check has answered already; the request falls through to here.
        if not self.answered:
            self._json(404, {"error": "Not found"})

    def _json(self, status: int, payload, extra: dict | None = None) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8", extra)

    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'",
        )
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)


def _hook(building) -> str:
    """Where GitHub sends events: the office's Null Colony address, at its hooks door."""
    address = building.identity().get("mcp") or ""
    return address[: -len("/mcp")] + "/hooks/github" if address.endswith("/mcp") else ""


def _keeper_view(payload: dict) -> dict:
    """The board, the projects, the latest of the log, and how full each notebook is. Never what is in one."""
    tasks = [work.shown(task, payload["badges"]) for task in work.board(payload)]
    notebooks = {badge_id: len(entries) for badge_id, entries in payload["notebooks"].items()}
    return {
        "tasks": tasks, "projects": work.projects(payload, None), "notebooks": notebooks,
        "log": payload["log"][-50:][::-1], "chain": work.verify(payload),
    }


def handler_for(office: Office, building=OFFICE) -> type[Handler]:
    return type("OfficeHandler", (Handler,), {"office": office, "building": building})


def serve(port: int | None = None) -> None:
    OFFICE.run(port)
