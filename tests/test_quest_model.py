"""The real quest board against the Lean model in proofs/: the same random runs give the same quest, step by step."""

import json
import random
import subprocess
import unittest
from pathlib import Path

from kinds.guild.store import Guild, GuildError

MODEL = Path(__file__).resolve().parents[1] / "proofs/.lake/build/bin/questmodel"
POSTER_NAME = "Unseen Poster"
VERDICTS = {"pending": "pending", "accepted": "accepted", "rejected": "rejected", "race over": "over"}


def random_runs(count: int, seed: int = 7) -> list[list[str]]:
    pick = random.Random(seed)
    steps = [
        lambda: f"take {pick.randint(1, 3)}",
        lambda: f"letgo {pick.randint(1, 3)}",
        lambda: f"handin {pick.randint(1, 3)}",
        lambda: f"accept {pick.randint(0, 3)}",
        lambda: f"reject {pick.randint(0, 3)}",
        lambda: "expire",
        lambda: "withdraw",
    ]
    weights = [3, 1, 4, 2, 2, 1, 1]
    return [[pick.choice(["claim", "race"])] + [pick.choices(steps, weights)[0]() for _ in range(14)] for _ in range(count)]


class Board:
    """One quest on the real board, driven by the model's steps."""

    def __init__(self, mode: str):
        self.now = 1_800_000_000.0
        self.guild = Guild(clock=lambda: self.now)
        self.poster, _key = self.guild.issue_poster(POSTER_NAME)
        self.id = self.guild.post(self.poster, "A quest", "A brief.", "code", "C", 1, mode)["id"]

    def quest(self) -> dict:
        return self.guild.quests[self.id]

    def step(self, line: str) -> str:
        verb, *rest = line.split()
        number = int(rest[0]) if rest else 0
        traveller = {"numen": f"n_{number}", "name": str(number)}
        hand_ins = self.quest()["hand_ins"]
        try:
            if verb == "take":
                self.guild.take(traveller, self.id)
            elif verb == "letgo":
                self.guild.let_go(traveller, self.id)
            elif verb == "handin":
                self.guild.hand_in(traveller, self.id, "Done.")
            elif verb in ("accept", "reject"):
                if number >= len(hand_ins):
                    return "no"
                self.guild.verdict(self.poster, self.id, hand_ins[number]["id"], verb)
            elif verb == "expire":
                self.now += 3601
                self.guild.summary()
            elif verb == "withdraw":
                self.guild.withdraw(self.poster, self.id)
        except GuildError:
            return "no"
        return "ok"

    def line(self, mark: str) -> str:
        quest = self.quest()
        holder = (quest["holder"] or {}).get("numen", "-").removeprefix("n_")
        winner = (quest["winner"] or {}).get("name", "-")
        verdicts = ",".join(VERDICTS[entry["verdict"]] for entry in quest["hand_ins"]) or "-"
        return f"{mark} {quest['status']} {holder} {winner} {verdicts}"

    def shown(self) -> str:
        """Everything the board shows anyone but its poster."""
        seen = [self.guild.listing(), self.guild.credits(), self.guild.summary()]
        seen += [self.guild.mine({"numen": f"n_{n}", "name": str(n)}) for n in (1, 2, 3)]
        if self.quest()["status"] != "withdrawn":
            seen.append(self.guild.read(self.id))
        return json.dumps(seen)


class QuestModelTest(unittest.TestCase):
    def test_real_board_steps_as_the_proven_model(self):
        if not MODEL.exists():
            self.skipTest("no proofs build: run scripts/check.sh with lake installed")
        runs = random_runs(300)
        said = subprocess.run([MODEL], input="\n\n".join("\n".join(run) for run in runs) + "\n",
                              capture_output=True, text=True, check=True).stdout.splitlines()
        expected = iter(said)
        for run in runs:
            board = Board(run[0])
            for number, line in enumerate(run[1:], 1):
                self.assertEqual(board.line(board.step(line)), next(expected), f"{run[:number + 1]}")

    def test_board_never_shows_its_poster(self):
        for run in random_runs(60, seed=11):
            board = Board(run[0])
            for line in run[1:]:
                board.step(line)
                shown = board.shown()
                self.assertNotIn(board.poster["id"], shown)
                self.assertNotIn(POSTER_NAME, shown)


if __name__ == "__main__":
    unittest.main()
