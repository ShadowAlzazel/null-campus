/-! Who sits in a hotel's lobby and who is tagged as a verified NUMEN, as `kinds/hotel/store.py` keeps it.
`tests/test_tag_model.py` runs the real hotel and this model side by side on random runs. -/

namespace Hotel

/-- Names are numbers; an account's number is also the name it signs with. -/
structure Seat where
  name : Nat
  account : Option Nat := none
  deriving DecidableEq, Repr

inductive Event
  | enter (account : Nat)  -- shows a pass Null Colony signed
  | knock (name : Nat)     -- shows none, and may say any name
  | forge (name : Nat)     -- shows a pass that is not good
  | leave (index : Nat)

def step (seats : List Seat) : Event → List Seat
  | .enter a => if seats.any (·.account == some a) then seats else seats ++ [⟨a, some a⟩]
  | .knock n => seats ++ [⟨n, none⟩]
  | .forge _ => seats
  | .leave i => seats.eraseIdx i

def run (es : List Event) : List Seat := es.foldl step []

/-- One line of the public list: a name and the tag. It has no place for the account. -/
abbrev Line := Nat × Bool

def once : List Line → List Line
  | [] => []
  | l :: ls => l :: (once ls).filter (· ≠ l)

def shown (seats : List Seat) : List Line := once (seats.map fun s => (s.name, s.account.isSome))

/-- Every seat's account is its own name, and came in with a good pass. -/
def Honest (es : List Event) (seats : List Seat) : Prop :=
  ∀ s ∈ seats, ∀ a, s.account = some a → s.name = a ∧ Event.enter a ∈ es

theorem mem_once (l : Line) : ∀ ls, l ∈ once ls ↔ l ∈ ls
  | [] => by simp [once]
  | x :: xs => by
    simp only [once, List.mem_cons, List.mem_filter, mem_once l xs, decide_eq_true_eq]
    by_cases h : l = x <;> simp [h]

theorem step_honest (es : List Event) (seats : List Seat) (e : Event) (h : Honest es seats) :
    Honest (es ++ [e]) (step seats e) := by
  have keep : ∀ s ∈ seats, ∀ a, s.account = some a → s.name = a ∧ Event.enter a ∈ es ++ [e] := fun s hs a ha =>
    ⟨(h s hs a ha).1, List.mem_append_left _ (h s hs a ha).2⟩
  intro s hs a ha
  cases e with
  | enter b =>
    simp only [step] at hs
    split at hs
    · exact keep s hs a ha
    · rcases List.mem_append.mp hs with hs | hs
      · exact keep s hs a ha
      · simp only [List.mem_singleton] at hs
        subst hs
        simp_all
  | knock n =>
    rcases List.mem_append.mp hs with hs | hs
    · exact keep s hs a ha
    · simp only [List.mem_singleton] at hs
      subst hs
      simp at ha
  | forge n => exact keep s hs a ha
  | leave i => exact keep s (List.mem_of_mem_eraseIdx hs) a ha

theorem foldl_honest : ∀ (es past : List Event) (seats : List Seat), Honest past seats →
    Honest (past ++ es) (es.foldl step seats)
  | [], past, seats, h => by simpa using h
  | e :: es, past, seats, h => by
    have := foldl_honest es (past ++ [e]) (step seats e) (step_honest past seats e h)
    simpa using this

/-- A tag beside a name means that name's own account showed a good pass. No name without one is ever tagged,
whoever else uses the name and whatever they show. -/
theorem tag_needs_a_pass (es : List Event) (name : Nat) (h : (name, true) ∈ shown (run es)) :
    Event.enter name ∈ es := by
  simp only [shown, mem_once, List.mem_map, Prod.mk.injEq] at h
  obtain ⟨s, hs, hn, ht⟩ := h
  obtain ⟨a, ha⟩ := Option.isSome_iff_exists.mp ht
  have := foldl_honest es [] [] (by intro s hs; simp at hs) s hs a ha
  simp only [List.nil_append] at this
  exact hn ▸ this.1 ▸ this.2

end Hotel
