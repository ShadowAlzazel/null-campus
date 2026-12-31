# Proofs

A Lean model of one guild quest (`Guild/Quest.lean`) and what is proven of it (`Guild/Proofs.lean`):

- `one_winner`: whatever happens to a claim or a race, at most one hand-in is accepted, and the winner is its author.
- `winner_keeps_credit`: a finished quest stays done and keeps its winner, whatever comes after.
- `withdrawn_stays_off`: a withdrawn quest is never open to take again. Only its waiting work can still be accepted.
- `board_ignores_poster`: what the board shows of a quest is the same whoever posted it, after any run of steps.

`tests/test_quest_model.py` holds the real `kinds/guild/store.py` to the model: 300 random runs, step by step, through the `questmodel` program built here. It also checks that nothing the board shows names the poster.

`scripts/check.sh` runs `lake build` here when Lean is installed ([elan](https://github.com/leanprover/elan)), and says so when it is not. The toolchain is pinned in `lean-toolchain`. No Mathlib, so a build takes seconds once the toolchain is in.

Not proven: the Concierge's side of a quest copy (that a guild is sent only the words, never the ticket). That lives in null-concierge.
