"""A request body is read before the reply, so the next request on the connection is its own."""

import http.client
import os
import re
import socket
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

from building import listen, relay
from building.listen import BodyHandler


class Refuser(BodyHandler):
    max_body = 64

    def log_message(self, fmt, *args):
        return

    def do_POST(self):
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")


class Sockets(unittest.TestCase):
    def serve(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def exchange(self, port, raw):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            conn.sendall(raw)
            conn.shutdown(socket.SHUT_WR)
            chunks = []
            while chunk := conn.recv(65536):
                chunks.append(chunk)
        return b"".join(chunks).decode("utf-8", "replace")

    def statuses(self, reply):
        return re.findall(r"HTTP/1\.1 (\d{3}) ", reply)


class BodyTest(Sockets):
    def test_a_refused_body_does_not_leak_into_the_next_request(self):
        port = self.serve(Refuser)
        body = b'{"jsonrpc": "2.0", "id": 1, "method": "initialize"}'
        raw = (
            b"POST /anything HTTP/1.1\r\nHost: x\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
            + b"GET /next HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
        )
        self.assertEqual(self.statuses(self.exchange(port, raw)), ["404", "200"])

    def test_a_body_too_large_closes_the_connection(self):
        port = self.serve(Refuser)
        body = b"x" * 200
        raw = (
            b"POST /anything HTTP/1.1\r\nHost: x\r\nContent-Length: 200\r\n\r\n" + body
            + b"GET /next HTTP/1.1\r\nHost: x\r\n\r\n"
        )
        self.assertEqual(self.statuses(self.exchange(port, raw)), ["404"])


class Echo(BodyHandler):
    max_body = 64

    def log_message(self, fmt, *args):
        return

    def do_POST(self):
        large = self.body_too_large()
        said = b"" if large else self.raw_body()
        self.send_response(413 if large else 200)
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)


class ChunkedTest(Sockets):
    """An app that never says how long its body is reaches a building in chunks, through Caddy."""

    HEAD = b"POST /mcp HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n"
    NEXT = b"POST /next HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\nConnection: close\r\n\r\nnext"

    def test_a_body_in_chunks_is_read_whole_and_the_next_request_is_its_own(self):
        port = self.serve(Echo)
        for body in (b"5\r\nhello\r\n6;a=b\r\n there\r\n0\r\n\r\n", b"B\r\nhello there\r\n0\r\nX-Sum: 1\r\n\r\n"):
            reply = self.exchange(port, self.HEAD + b"\r\n" + body + self.NEXT)
            self.assertEqual(self.statuses(reply), ["200", "200"])
            self.assertIn("\r\n\r\nhello there", reply)
            self.assertTrue(reply.endswith("next"))

    def test_too_many_chunks_are_refused_and_the_connection_closes(self):
        body = b"20\r\n" + b"x" * 32 + b"\r\n21\r\n" + b"x" * 33 + b"\r\n0\r\n\r\n"
        reply = self.exchange(self.serve(Echo), self.HEAD + b"\r\n" + body + self.NEXT)
        self.assertEqual(self.statuses(reply), ["413"])

    def test_a_length_that_cannot_be_trusted_is_never_read_and_the_connection_closes(self):
        port = self.serve(Echo)
        good = b"5\r\nhello\r\n0\r\n\r\n"
        for head, body in ((self.HEAD + b"Content-Length: 4\r\n", good), (self.HEAD + b"Transfer-Encoding: chunked\r\n", good),
                           (self.HEAD.replace(b"chunked", b"gzip, chunked"), good), (self.HEAD, b"-5\r\nhello\r\n0\r\n\r\n"),
                           (self.HEAD, b"0x5\r\nhello\r\n0\r\n\r\n"), (self.HEAD, b"4\r\nhello\r\n0\r\n\r\n")):
            reply = self.exchange(port, head + b"\r\n" + body + self.NEXT)
            self.assertEqual(self.statuses(reply), ["200"], (head, body))
            self.assertNotIn("hello", reply)


class PortTest(unittest.TestCase):
    """A building never shares its port. A clash stops it at start, and the check names it."""

    def held(self):
        squatter = socket.socket()
        squatter.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        squatter.bind(("127.0.0.1", 0))
        squatter.listen()
        self.addCleanup(squatter.close)
        return squatter.getsockname()[1]

    def test_a_building_will_not_share_its_port(self):
        from building.listen import serve

        number = self.held()
        with self.assertRaises(OSError) as refused:
            serve(number, Refuser, "Test", local=True)
        self.assertIn("Another program holds it", str(refused.exception))
        with self.assertRaises(OSError):
            serve(number, Refuser, "Test")


class HotelKeeperTest(unittest.TestCase):
    """Caddy and the register connect from this machine too. What they pass on is not the keeper."""

    def test_the_keeper_is_at_this_machine_or_holds_the_key(self):

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.dict(os.environ, {"NULLCOLONY_DATA": tmp.name}):
            from kinds.hotel import http as hotel
            from kinds.hotel.building import HOTEL

            key = HOTEL.identity()["keeper"]
        server = ThreadingHTTPServer(("127.0.0.1", 0), hotel.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def status(**headers):
            conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
            conn.request("GET", "/api/rooms", headers=headers)
            code = conn.getresponse().status
            conn.close()
            return code

        self.assertEqual(status(), 200)
        for passed_on in ({"X-Forwarded-For": "203.0.113.9"}, {"Via": "1.1 Caddy"}, {"Via": "1.1 null-colony-register"},
                          {"Host": "nullcolony.net"}, {"Origin": "http://evil.example"}, {"X-Keeper-Key": "wrong"}):
            headers = passed_on if "X-Keeper-Key" not in passed_on else {"X-Forwarded-For": "203.0.113.9", **passed_on}
            self.assertEqual(status(**headers), 401, headers)
        self.assertEqual(status(**{"X-Forwarded-For": "203.0.113.9", "X-Keeper-Key": key}), 200)

    def test_buildings_listen_on_this_machine_by_default(self):

        from building.listen import open_to_all

        with mock.patch.dict(os.environ, {"NULLCOLONY_LISTEN": ""}):
            self.assertFalse(open_to_all())
        with mock.patch.dict(os.environ, {"NULLCOLONY_LISTEN": "all"}):
            self.assertTrue(open_to_all())


ROUTE = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
eth0\t00000000\t010012AC\t0003\t0\t0\t0\t00000000\t0\t0\t0
eth0\t000012AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
"""


class ContainerTest(unittest.TestCase):
    def route(self, text):
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".route") as table:
            table.write(text)
        self.addCleanup(os.unlink, table.name)
        return table.name

    def test_the_gateway_is_read_from_the_route_table(self):
        self.assertEqual(listen.container_gateway(self.route(ROUTE)), "172.18.0.1")
        self.assertIsNone(listen.container_gateway(self.route(ROUTE.splitlines()[0] + "\n")))
        self.assertIsNone(listen.container_gateway("/no/such/route"))

    def test_outside_a_container_only_loopback_is_this_machine(self):
        with mock.patch.dict(os.environ, {"NULLCOLONY_HOST_PEERS": "10.0.0.5"}, clear=True):
            self.assertEqual(listen.this_machine(), ("127.0.0.1", "::1"))

    def test_in_a_container_the_host_behind_the_gateway_is_this_machine_only_when_trusted(self):
        with mock.patch.object(listen, "container_gateway", return_value="172.18.0.1"):
            trusted = {"NULLCOLONY_CONTAINER": "1", "NULLCOLONY_TRUST_GATEWAY": "1", "NULLCOLONY_HOST_PEERS": "10.0.0.5, "}
            with mock.patch.dict(os.environ, trusted, clear=True):
                self.assertEqual(listen.this_machine(), ("127.0.0.1", "::1", "172.18.0.1", "10.0.0.5"))
            # The image alone, as on a cloud host: only the container's own loopback is the keeper's.
            with mock.patch.dict(os.environ, {"NULLCOLONY_CONTAINER": "1", "NULLCOLONY_HOST_PEERS": "10.0.0.5"}, clear=True):
                self.assertEqual(listen.this_machine(), ("127.0.0.1", "::1"))

    def request(self, peer, **headers):
        return SimpleNamespace(client_address=(peer, 40000), headers={"Host": "localhost:9012", **headers})

    def test_made_here_through_the_gateway_but_never_through_caddy(self):
        with mock.patch.dict(os.environ, {"NULLCOLONY_CONTAINER": "1", "NULLCOLONY_TRUST_GATEWAY": "1"}, clear=True), \
                mock.patch.object(listen, "container_gateway", return_value="172.18.0.1"):
            self.assertTrue(listen.made_here(self.request("172.18.0.1")))
            self.assertFalse(listen.made_here(self.request("172.18.0.1", **{"X-Forwarded-For": "198.51.100.7"})))
            self.assertFalse(listen.made_here(self.request("172.18.0.2")))
        for env in ({}, {"NULLCOLONY_CONTAINER": "1"}):
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(listen, "container_gateway", return_value="172.18.0.1"):
                self.assertFalse(listen.made_here(self.request("172.18.0.1")))

    def test_local_means_the_container_network_in_a_container(self):
        made = []

        class Fake:
            def __init__(self, family, address, handler):
                made.append(address[0])
                self.server_address = address

            def serve_forever(self):
                return

            def server_close(self):
                return

        with mock.patch.object(listen, "_Server", Fake), mock.patch("builtins.print"):
            with mock.patch.dict(os.environ, {}, clear=True):
                listen.serve(1, None, "Office", local=True)
            self.assertEqual(made, ["127.0.0.1", "::1"])
            made.clear()
            with mock.patch.dict(os.environ, {"NULLCOLONY_CONTAINER": "1"}, clear=True):
                listen.serve(1, None, "Office", local=True)
            self.assertEqual(made, ["0.0.0.0", "::"])


class CloudVisitorTest(unittest.TestCase):
    def request(self, **headers):
        return SimpleNamespace(client_address=("172.16.0.2", 4000), headers=headers, command="POST", path="/mcp")

    def test_a_cloud_proxys_own_header_names_the_visitor(self):
        spoofed = {"X-Forwarded-For": "6.6.6.6, 203.0.113.9", "Fly-Client-IP": "203.0.113.9"}
        with mock.patch.dict(os.environ, {}, clear=True):
            # Unset, forged X-Forwarded-For is ignored and the connection's own peer address is kept.
            self.assertEqual(relay.visitor(self.request(**spoofed), None), "172.16.0.2")
            self.assertEqual(relay.visitor(self.request(), None), "172.16.0.2")
        with mock.patch.dict(os.environ, {"NULLCOLONY_TRUST_PROXY": "172.16.0.0/16"}, clear=True):
            self.assertEqual(relay.visitor(self.request(**spoofed), None), "6.6.6.6")
        with mock.patch.dict(os.environ, {"NULLCOLONY_CLIENT_HEADER": "Fly-Client-IP"}, clear=True):
            self.assertEqual(relay.visitor(self.request(**spoofed), None), "203.0.113.9")
            self.assertEqual(relay.visitor(self.request(), None), "172.16.0.2")


if __name__ == "__main__":
    unittest.main()
