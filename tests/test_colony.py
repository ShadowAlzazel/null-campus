"""Several buildings together: checked before they start, started again when they stop, all stopped at once."""

import contextlib
import io
import os
import signal
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import colony
from kinds import preflight
from kinds.exchange.building import EXCHANGE, Workshop
from kinds.guild.building import GUILD
from kinds.hotel.building import HOTEL
from kinds.office.building import OFFICE

ROOT = Path(__file__).resolve().parents[1]


def spare_port():
    with socket.socket() as spare:
        spare.bind(("127.0.0.1", 0))
        return spare.getsockname()[1]


class PreflightTest(unittest.TestCase):
    def test_a_held_port_is_found_and_named(self):
        with socket.socket() as holder:
            holder.bind(("127.0.0.1", 0))
            holder.listen()
            number = holder.getsockname()[1]
            self.assertFalse(preflight.is_free(number, local=True))
            with mock.patch.dict(os.environ, {"EXCHANGE_PORT": str(number)}):
                self.assertIn((False, True), [(ok, str(number) in said) for ok, said in preflight.checks(["exchange"])])
        self.assertTrue(preflight.is_free(number, local=True))

    def test_it_knows_each_kinds_own_port(self):
        self.assertEqual(preflight.PORTS, {building.kind: building.default_port for building in (HOTEL, OFFICE, EXCHANGE, Workshop(), GUILD)})


class CaddyTest(unittest.TestCase):
    def test_the_caddy_site_passes_on_only_public_paths_of_buildings_with_a_public_address(self):
        public = {"GUILD_PUBLIC_URL": "https://home.example.net/b/guild", "OFFICE_PUBLIC_URL": ""}
        with mock.patch.dict(os.environ, public):
            site = colony.caddy(["office", "guild"])
        self.assertIn("@guild path /b/guild/mcp /b/guild/api/summary", site)
        self.assertIn("reverse_proxy 127.0.0.1:9016", site)
        self.assertIn("# office: no public HTTPS address set", site)
        self.assertNotIn("keeper", site)

    def test_a_hotels_older_chat_is_passed_on_and_its_rooms_are_not(self):
        self.assertIn("/api/colonies/*/chat", preflight.PUBLIC["hotel"])
        self.assertFalse({"/api/rooms", "/api/colonies", "/api/colonies/*"} & set(preflight.PUBLIC["hotel"]))


class RunningTest(unittest.TestCase):
    def test_one_that_keeps_falling_over_waits_longer_each_time(self):
        now = [0.0]
        building = colony.Running("hotel", [sys.executable, "-c", "pass"], clock=lambda: now[0])
        waits = []
        with contextlib.redirect_stdout(io.StringIO()):
            building.start()
            for _ in range(7):
                building.process.wait()
                building.watch()
                waits.append(building.due - now[0])
                stopped = building.process
                building.watch()
                self.assertIs(building.process, stopped)
                now[0] = building.due
                building.watch()
                self.assertIsNot(building.process, stopped)
            building.process.wait()
            now[0] += 61
            building.watch()
        self.assertEqual(waits, [2, 4, 8, 16, 32, 60, 60])
        self.assertEqual(building.due - now[0], 2)


class TogetherTest(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "Windows has no signal to send another process here")
    def test_two_start_together_and_stop_together(self):
        with TemporaryDirectory() as kept:
            ports = {"EXCHANGE_PORT": str(spare_port()), "WORKSHOP_PORT": str(spare_port())}
            env = {**os.environ, **ports, "NULLCOLONY_DATA": kept, "REGISTER_URL": "none"}
            process = subprocess.Popen([sys.executable, "colony.py", "--only", "workshop,exchange"], cwd=ROOT, env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.addCleanup(process.stdout.close)
            waiting = {f"[{kind}]" for kind in ("exchange", "workshop")}
            lines = []
            for line in process.stdout:
                lines.append(line)
                if "listening on port" in line:
                    waiting.discard(line.split()[0])
                if not waiting:
                    break
            self.assertFalse(waiting, "".join(lines))
            process.send_signal(signal.SIGTERM)
            process.stdout.read()
            self.assertEqual(process.wait(timeout=15), 0)
            for _ in range(20):
                if all(preflight.is_free(int(port), local=True) for port in ports.values()):
                    return
                time.sleep(0.1)
            self.fail("A building was left running.")


if __name__ == "__main__":
    unittest.main()
