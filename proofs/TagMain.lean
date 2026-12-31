import Hotel

/-! Reads runs on stdin, one step a line and a blank line between runs, and prints the public list after each step.
Steps are `enter 1`, `knock 1`, `forge 1` and `leave 0`; a tagged name has a `*`. -/

open Hotel

def parse : List String → Option Event
  | ["enter", a] => a.toNat?.map .enter
  | ["knock", n] => n.toNat?.map .knock
  | ["forge", n] => n.toNat?.map .forge
  | ["leave", i] => i.toNat?.map .leave
  | _ => none

def line (seats : List Seat) : String :=
  " ".intercalate ("seen" :: (shown seats).map fun (name, tag) => s!"{name}{if tag then "*" else ""}")

partial def loop (stdin : IO.FS.Stream) (seats : List Seat) : IO Unit := do
  let text := (← stdin.getLine)
  if text.isEmpty then return
  match (text.trimAscii.toString.splitOn " ").filter (· ≠ "") with
  | [] => loop stdin []
  | words =>
    match parse words with
    | some e =>
      IO.println (line (step seats e))
      loop stdin (step seats e)
    | none => throw (IO.userError s!"not a step: {text}")

def main : IO Unit := do loop (← IO.getStdin) []
