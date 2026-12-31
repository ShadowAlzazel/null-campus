"""NULY-16: the verified tag. The real hotel against the Lean model in proofs/, and what the tag gives away: nothing."""

import json
import random
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.asymmetric import ed25519

from building import passes
from kinds.hotel.network import handle_hotel
from kinds.hotel.store import Store
from tests.test_passes import NOW, PUBLIC, signed

MODEL = Path(__file__).resolve().parents[1] / "proofs/.lake/build/bin/tagmodel"
FORGER = ed25519.Ed25519PrivateKey.generate()
HELLO = {"jsonrpc": "2.0", "id": 1, "method": "initialize"}


def random_runs(count: int, seed: int = 16) -> list[list[str]]:
    pick = random.Random(seed)
    steps = [lambda: f"enter {pick.randint(1, 3)}", lambda: f"knock {pick.randint(1, 3)}",
             lambda: f"forge {pick.randint(1, 3)}", lambda: f"leave {pick.randint(0, 4)}"]
    return [[pick.choices(steps, [3, 3, 1, 3])[0]() for _ in range(12)] for _ in range(count)]


class Lobby:
    """The real hotel's lobby, driven by the model's steps, with real passes at its door."""

    def __init__(self):
        self.store = Store(None, idle_seconds=0, seats_per_address=0)
        self.store.set_capacity(self.store.lobby_id(), 12)

    def step(self, line: str) -> None:
        verb, number = line.split()
        if verb == "knock":
            handle_hotel(self.store, {**HELLO, "params": {"clientInfo": {"name": number}}}, None)
        elif verb == "leave":
            seats = self.store.get(self.store.lobby_id()).seats
            if int(number) < len(seats):
                self.store.clear_seat(self.store.lobby_id(), seats[int(number)].id)
        else:
            token = signed(*([FORGER] if verb == "forge" else []), numen=f"n_secret{number}", name=number)
            try:
                guest = passes.check(token, PUBLIC, "h_here", NOW + 10)
            except passes.PassError:
                return
            handle_hotel(self.store, HELLO, None, guest=guest)

    def shown(self) -> str:
        lobby = self.store.snapshot()["floors"][0]["lobby"]
        return " ".join(["seen", *(seat["name"] + ("*" if seat.get("verified") else "") for seat in lobby["seats"])])


class TagTest(unittest.TestCase):
    def test_real_lobby_tags_as_the_proven_model(self):
        if not MODEL.exists():
            self.skipTest("no proofs build: run scripts/check.sh with lake installed")
        runs = random_runs(200)
        said = subprocess.run([MODEL], input="\n\n".join("\n".join(run) for run in runs) + "\n",
                              capture_output=True, text=True, check=True).stdout.splitlines()
        expected = iter(said)
        for run in runs:
            lobby = Lobby()
            for number, line in enumerate(run, 1):
                lobby.step(line)
                self.assertEqual(lobby.shown(), next(expected).strip(), f"{run[:number]}")

    def test_the_tag_names_no_account_and_asks_no_one(self):
        lobby = Lobby()
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("a tag asked the network")):
            for line in ("enter 1", "knock 1", "knock 2"):
                lobby.step(line)
            shown = lobby.store.snapshot()
        self.assertEqual(lobby.shown(), "seen 1* 1 2")
        self.assertNotIn("n_secret", json.dumps(shown))
        self.assertEqual([(guest["name"], guest.get("verified")) for guest in shown["guests"]],
                         [("1", True), ("1", None), ("2", None)])

    def test_a_tag_is_worked_out_and_never_kept(self):
        # So an older hotel can still open the file, and a seat kept from before is tagged at once.
        lobby = Lobby()
        lobby.step("enter 1")
        lobby.store.snapshot()
        self.assertNotIn("verified", json.dumps([colony.public() for colony in lobby.store.colonies.values()]))


if __name__ == "__main__":
    unittest.main()
