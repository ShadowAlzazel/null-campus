"""Listen on IPv4 and IPv6. localhost is often ::1, not 127.0.0.1."""

from __future__ import annotations

import errno
import logging
import os
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import urlparse

REQUESTS = logging.getLogger("null-campus.requests")
REQUESTS.propagate = False
LOG_BYTES, LOGS_KEPT = 1_000_000, 3


def keep_log(file: Path) -> None:
    """Write one line for each request answered to this file, and let the oldest lines go."""
    file.parent.mkdir(parents=True, exist_ok=True)
    kept = RotatingFileHandler(file, maxBytes=LOG_BYTES, backupCount=LOGS_KEPT, encoding="utf-8")
    kept.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%dT%H:%M:%S%z"))
    REQUESTS.handlers[:] = [kept]
    REQUESTS.setLevel(logging.INFO)


class BodyHandler(BaseHTTPRequestHandler):
    """Every request body is read off the socket before the reply goes out.

    A connection is kept open between requests. A body left unread would be taken for the
    start of the next request on that connection. A body too large to read closes the
    connection instead.
    """

    protocol_version = "HTTP/1.1"
    max_body = 1_000_000

    def parse_request(self) -> bool:
        self._raw = b""
        self._answered = False
        self._too_large = False
        ok = super().parse_request()
        if ok:
            self._raw = None
        return ok

    def raw_body(self) -> bytes:
        if self._raw is not None:
            return self._raw
        self._raw = b""
        if self.headers.get("Transfer-Encoding"):
            self._raw = self._in_chunks()
            return self._raw
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > self.max_body:
            self.close_connection = True
            return self._raw
        if length:
            self._raw = self.rfile.read(length)
        return self._raw

    def _in_chunks(self) -> bytes:
        """A body sent with no length, as Caddy passes one on from an app that never said it. One that is too
        long, or cannot be read for certain, counts as none, and the connection closes."""
        coding = self.headers.get_all("Transfer-Encoding") or []
        if [said.strip().lower() for said in coding] != ["chunked"] or "Content-Length" in self.headers:
            self.close_connection = True
            return b""
        body = b""
        while True:
            line = self.rfile.readline(1024)
            size = line.partition(b";")[0].strip()
            if not line.endswith(b"\n") or not re.fullmatch(rb"[0-9a-fA-F]{1,8}", size):
                break
            length = int(size, 16)
            if not length:
                if self._past_trailers():
                    return body
                break
            if len(body) + length > self.max_body:
                self._too_large = True
                break
            part = self.rfile.read(length)
            if len(part) < length or self.rfile.readline(3) != b"\r\n":
                break
            body += part
        self.close_connection = True
        return b""

    def _past_trailers(self) -> bool:
        for _ in range(20):
            line = self.rfile.readline(1024)
            if line in (b"\r\n", b"\n"):
                return True
            if not line.endswith(b"\n"):
                return False
        return False

    def body_too_large(self) -> bool:
        if self.headers.get("Transfer-Encoding"):
            self.raw_body()
            return self._too_large
        try:
            return int(self.headers.get("Content-Length") or 0) > self.max_body
        except ValueError:
            return True

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        # Never what follows the ?: hotel IDs and keys travel there. Never who asked.
        asked = getattr(self, "path", "").partition("?")[0][:200]
        method = getattr(self, "command", None) or "-"
        REQUESTS.info("%s %s %s", method[:16], "".join(c if c.isprintable() else "?" for c in asked), int(code))

    def send_response(self, code: int, message: str | None = None) -> None:
        if getattr(self, "_raw", b"") is None:
            self.raw_body()
        self._answered = True
        super().send_response(code, message)

    @property
    def answered(self) -> bool:
        """This request has its reply. A second one would be read as the answer to the next request."""
        return getattr(self, "_answered", False)


LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
FORWARDED = ("X-Forwarded-For", "X-Forwarded-Host", "Forwarded", "Via", "X-Real-IP")


def open_to_all() -> bool:
    """Every building listens on this machine only, unless NULLCOLONY_LISTEN=all. Caddy, on the same
    machine, is the one door to the internet: a forwarded router port reaches nothing else."""
    return os.environ.get("NULLCOLONY_LISTEN", "").strip().lower() == "all"


def in_container() -> bool:
    """Running in the colony's container image, which says so."""
    return os.environ.get("NULLCOLONY_CONTAINER") == "1"


def container_gateway(route: str = "/proc/net/route") -> str | None:
    """Inside a container, the address the host machine's requests arrive from: the default gateway."""
    try:
        with open(route, encoding="ascii") as table:
            for line in table.readlines()[1:]:
                fields = line.split()
                if len(fields) > 2 and fields[1] == "00000000":
                    return socket.inet_ntoa(bytes.fromhex(fields[2])[::-1])
    except (OSError, ValueError):
        return None
    return None


def this_machine() -> tuple[str, ...]:
    """The peers that are this machine. Loopback; and, inside a container whose host says so, its
    gateway, which is how the host reaches a port the container publishes.

    Only compose.yaml says so (NULLCOLONY_TRUST_GATEWAY=1): it publishes every port on the host's
    loopback only, so through the gateway comes only the host itself. The image does not: on a cloud
    host the gateway may be the platform's router, carrying the internet. There the keeper's machine is
    the container itself, reached by a shell inside it. NULLCOLONY_HOST_PEERS adds more, for a container
    runtime that brings host traffic from another address."""
    peers = ["127.0.0.1", "::1"]
    if in_container() and os.environ.get("NULLCOLONY_TRUST_GATEWAY") == "1":
        gateway = container_gateway()
        if gateway:
            peers.append(gateway)
        peers += [peer.strip() for peer in os.environ.get("NULLCOLONY_HOST_PEERS", "").split(",") if peer.strip()]
    return tuple(peers)


def made_here(handler) -> bool:
    """A request made on this machine, from the building's own page.

    A loopback address (or, in a container, the host behind its gateway), nothing passed on by Caddy
    or the register (no forwarding headers), a local Host (no DNS rebinding), and the same origin (no
    other website in the keeper's browser).
    """
    if handler.client_address[0] not in this_machine():
        return False
    if any(handler.headers.get(name) for name in FORWARDED):
        return False
    host = handler.headers.get("Host") or ""
    if urlparse(f"//{host}").hostname not in LOCAL_HOSTS:
        return False
    if (handler.headers.get("Sec-Fetch-Site") or "same-origin") not in ("same-origin", "none"):
        return False
    origin = handler.headers.get("Origin")
    return not origin or origin == f"http://{host}"


def claim(sock: socket.socket) -> None:
    """Hold the port alone. On Windows, SO_REUSEADDR lets another program bind the same port, so a
    second listener could quietly take some of the traffic. SO_EXCLUSIVEADDRUSE forbids that, and a
    clash fails here, at start, instead of half working."""
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)


class _Server(ThreadingHTTPServer):
    # Elsewhere SO_REUSEADDR only lets a restart reclaim the port at once. On Windows it would
    # let two programs share it, so there the port is claimed exclusively instead.
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")

    def __init__(self, family: int, address, handler):
        self.address_family = family
        super().__init__(address, handler)

    def server_bind(self):
        claim(self.socket)
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        super().server_bind()


def serve(port: int, handler, label: str, local: bool = False) -> None:
    """Listen on every address, or with local only on this machine's own.

    In the container image local means the container's own network, which is private to it: a
    container's loopback cannot be reached through a published port. The compose file publishes each
    port on the host's loopback only, so the building is still reachable from this machine alone.
    """
    if local and not in_container():
        targets = [(socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")]
    else:
        targets = [(socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")]
    servers = []
    refused = []
    for family, host in targets:
        try:
            servers.append(_Server(family, (host, port), handler))
        except OSError as exc:
            # An address family this machine lacks is fine. A port someone else holds is not.
            if exc.errno in (errno.EADDRINUSE, errno.EACCES) or getattr(exc, "winerror", None) in (10013, 10048):
                refused.append(f"{host}:{port}")
            continue
    if refused or not servers:
        for server in servers:
            server.server_close()
        held = ", ".join(refused) or f"port {port}"
        raise OSError(f"{label} could not take {held}. Another program holds it: stop it, or choose another port")
    names = ", ".join(server.server_address[0] for server in servers)
    print(f"{label} listening on port {port} ({names})", flush=True)
    for extra in servers[1:]:
        threading.Thread(target=extra.serve_forever, name=label, daemon=True).start()
    servers[0].serve_forever()
