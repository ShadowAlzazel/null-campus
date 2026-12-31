/-! One quest on a guild's board, as `kinds/guild/store.py` keeps it, with time as an `expire` step.
`tests/test_quest_model.py` runs the real board and this model side by side on random runs. -/

namespace Guild

inductive Mode | claim | race
  deriving DecidableEq, Repr

inductive Status | «open» | held | review | done | closed | withdrawn
  deriving DecidableEq, Repr

inductive Verdict | pending | accepted | rejected | over
  deriving DecidableEq, Repr

structure HandIn where
  by_ : Nat
  verdict : Verdict
  deriving DecidableEq, Repr

structure Quest where
  poster : Nat
  mode : Mode
  status : Status := .open
  holder : Option Nat := none
  handIns : List HandIn := []
  winner : Option Nat := none
  deriving Repr

inductive Event
  | take (traveller : Nat)
  | letGo (traveller : Nat)
  | handIn (traveller : Nat)
  | accept (index : Nat)
  | reject (index : Nat)
  | expire
  | withdraw

def waiting (t : Nat) (hs : List HandIn) : Bool :=
  hs.any fun h => h.by_ == t && h.verdict == .pending

/-- Accept hand-in `i`: every other one still pending loses the race. -/
def settle : Nat → List HandIn → List HandIn
  | _, [] => []
  | 0, h :: hs => { h with verdict := .accepted } :: settle (hs.length + 1) hs
  | i + 1, h :: hs => (if h.verdict = .pending then { h with verdict := .over } else h) :: settle i hs

def rejectAt : Nat → List HandIn → List HandIn
  | _, [] => []
  | 0, h :: hs => { h with verdict := .rejected } :: hs
  | i + 1, h :: hs => h :: rejectAt i hs

def pendingAt (i : Nat) (hs : List HandIn) : Bool :=
  match hs[i]? with
  | some h => h.verdict == .pending
  | none => false

/-- One step; `none` is a refusal, which leaves the quest as it was. -/
def step (q : Quest) : Event → Option Quest
  | .take t =>
    if q.status = .withdrawn ∨ q.mode = .race then none
    else if q.holder = some t then some q
    else if q.status ≠ .open then none
    else some { q with status := .held, holder := some t }
  | .letGo t =>
    if q.status = .withdrawn ∨ q.holder ≠ some t then none
    else some { q with status := .open, holder := none }
  | .handIn t =>
    if q.status = .withdrawn then none
    else if q.mode = .claim ∧ q.holder ≠ some t then none
    else if q.mode = .race ∧ q.status ≠ .open then none
    else if waiting t q.handIns then none
    else some { q with handIns := q.handIns ++ [⟨t, .pending⟩],
                       status := if q.mode = .claim then .review else q.status }
  | .accept i =>
    match q.handIns[i]? with
    | some h =>
      if h.verdict ≠ .pending then none
      else some { q with handIns := settle i q.handIns, status := .done, holder := none, winner := some h.by_ }
    | none => none
  | .reject i =>
    if !pendingAt i q.handIns then none
    else if q.holder.isSome ∧ q.holder = q.handIns[i]?.map (·.by_) then
      some { q with handIns := rejectAt i q.handIns, status := .open, holder := none }
    else some { q with handIns := rejectAt i q.handIns }
  | .expire =>
    if q.status = .held then some { q with status := .open, holder := none }
    else if q.mode = .race ∧ q.status = .open then some { q with status := .closed }
    else some q
  | .withdraw => if q.status = .done then none else some { q with status := .withdrawn, holder := none }

def apply (q : Quest) (e : Event) : Quest := (step q e).getD q

def run (q : Quest) (es : List Event) : Quest := es.foldl apply q

/-- What the board shows anyone about a quest. It has no place for the poster. -/
structure View where
  mode : Mode
  status : Status
  held : Bool
  handIns : Nat
  winner : Option Nat
  deriving DecidableEq

def view (q : Quest) : View := ⟨q.mode, q.status, q.holder.isSome, q.handIns.length, q.winner⟩

end Guild
