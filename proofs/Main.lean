import Guild

/-! Reads runs on stdin, one step a line and a blank line between runs, and prints the quest after each step.
The first line of a run is `claim` or `race`; then `take 1`, `letgo 1`, `handin 1`, `accept 0`, `reject 0`,
`expire` or `withdraw`. -/

open Guild

def parse : List String → Option Event
  | ["take", t] => t.toNat?.map .take
  | ["letgo", t] => t.toNat?.map .letGo
  | ["handin", t] => t.toNat?.map .handIn
  | ["accept", i] => i.toNat?.map .accept
  | ["reject", i] => i.toNat?.map .reject
  | ["expire"] => some .expire
  | ["withdraw"] => some .withdraw
  | _ => none

def Guild.Status.name : Status → String
  | .open => "open" | .held => "held" | .review => "review" | .done => "done" | .closed => "closed"
  | .withdrawn => "withdrawn"

def Guild.Verdict.name : Verdict → String
  | .pending => "pending" | .accepted => "accepted" | .rejected => "rejected" | .over => "over"

def line (q : Quest) : String :=
  let who := fun (t : Option Nat) => (t.map toString).getD "-"
  let verdicts := if q.handIns.isEmpty then "-" else ",".intercalate (q.handIns.map (·.verdict.name))
  s!"{q.status.name} {who q.holder} {who q.winner} {verdicts}"

partial def loop (stdin : IO.FS.Stream) (q : Option Quest) : IO Unit := do
  let text := (← stdin.getLine)
  if text.isEmpty then return
  let words := (text.trimAscii.toString.splitOn " ").filter (· ≠ "")
  match words, q with
  | [], _ => loop stdin none
  | ["claim"], none => loop stdin (some (fresh 0 .claim))
  | ["race"], none => loop stdin (some (fresh 0 .race))
  | _, some q =>
    match parse words with
    | some e =>
      let (mark, next) := match step q e with
        | some q' => ("ok", q')
        | none => ("no", q)
      IO.println s!"{mark} {line next}"
      loop stdin (some next)
    | none => throw (IO.userError s!"not a step: {text}")
  | _, none => throw (IO.userError s!"a run starts with claim or race: {text}")

def main : IO Unit := do loop (← IO.getStdin) none
