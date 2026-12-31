import Guild.Quest

/-! What holds for every quest, whatever happens to it: one winner at most, and the board never shows its poster. -/

namespace Guild

def accepted (hs : List HandIn) : List HandIn := hs.filter (·.verdict == .accepted)

def fresh (poster : Nat) (mode : Mode) : Quest := { poster, mode }

/-- The invariant: the winner is the author of the one accepted hand-in; once there is a winner nothing waits,
nobody holds the quest, and it is done; a race is never held, and neither is a withdrawn quest. -/
structure Good (q : Quest) : Prop where
  winner : (accepted q.handIns).map (·.by_) = q.winner.toList
  settled : q.winner.isSome → (∀ h ∈ q.handIns, h.verdict ≠ .pending) ∧ q.holder = none ∧ q.status = .done
  race : q.mode = .race → q.holder = none
  off : q.status = .withdrawn → q.holder = none

theorem settle_leaves_nothing_pending : ∀ (n : Nat) (hs : List HandIn), ∀ x ∈ settle n hs, x.verdict ≠ .pending
  | _, [] => by simp [settle]
  | 0, h :: hs => by
    intro x hx
    simp only [settle, List.mem_cons] at hx
    rcases hx with rfl | hx
    · simp
    · exact settle_leaves_nothing_pending _ hs x hx
  | i + 1, h :: hs => by
    intro x hx
    simp only [settle, List.mem_cons] at hx
    rcases hx with rfl | hx
    · split <;> simp_all
    · exact settle_leaves_nothing_pending i hs x hx

theorem settle_accepts_one : ∀ (i : Nat) (hs : List HandIn), accepted hs = [] →
    (accepted (settle i hs)).map (·.by_) = (hs[i]?.map (·.by_)).toList
  | _, [], _ => by simp [settle, accepted]
  | 0, h :: hs, hn => by
    simp only [accepted, List.filter_cons] at hn ⊢
    split at hn <;> simp_all [settle]
    have := settle_accepts_one (hs.length + 1) hs (by simpa [accepted] using hn)
    simpa [accepted] using this
  | i + 1, h :: hs, hn => by
    simp only [accepted, List.filter_cons] at hn ⊢
    split at hn
    · simp at hn
    · have := settle_accepts_one i hs (by simpa [accepted] using hn)
      simp only [settle]
      split <;> simp_all [accepted]

theorem reject_accepts_none : ∀ (i : Nat) (hs : List HandIn), accepted hs = [] → accepted (rejectAt i hs) = []
  | _, [], _ => by simp [rejectAt, accepted]
  | 0, h :: hs, hn => by
    simp only [accepted, List.filter_cons] at hn
    split at hn
    · simp at hn
    · simpa [rejectAt, accepted, List.filter_cons] using hn
  | i + 1, h :: hs, hn => by
    simp only [accepted, List.filter_cons] at hn
    split at hn
    · simp at hn
    · have := reject_accepts_none i hs (by simpa [accepted] using hn)
      simp_all [rejectAt, accepted]

theorem no_winner_of_pending {q : Quest} (good : Good q) (h : HandIn) (mem : h ∈ q.handIns)
    (pending : h.verdict = .pending) : q.winner = none := by
  cases w : q.winner with
  | none => rfl
  | some _ => exact absurd pending ((good.settled (by simp [w])).1 h mem)

theorem no_winner_of_open {q : Quest} (good : Good q) (s : q.status ≠ .done) : q.winner = none := by
  cases w : q.winner with
  | none => rfl
  | some _ => exact absurd (good.settled (by simp [w])).2.2 s

theorem step_good {q q' : Quest} (good : Good q) : ∀ e, step q e = some q' → Good q'
  | .take t, h => by
    simp only [step] at h
    split at h
    · simp at h
    · split at h
      · cases h; exact good
      · split at h
        · simp at h
        · cases h
          have nw := no_winner_of_open good (by simp_all)
          exact ⟨by simpa [nw] using good.winner, by simp [nw], by simp_all, by simp⟩
  | .letGo t, h => by
    simp only [step] at h
    split at h
    · simp at h
    · cases h
      have nw : q.winner = none := by
        cases w : q.winner with
        | none => rfl
        | some _ => have := (good.settled (by simp [w])).2.1; simp_all
      exact ⟨by simpa [nw] using good.winner, by simp [nw], by simp, by simp⟩
  | .handIn t, h => by
    simp only [step] at h
    split at h
    · simp at h
    split at h
    · simp at h
    split at h
    · simp at h
    split at h
    · simp at h
    cases h
    have nw : q.winner = none := by
      cases w : q.winner with
      | none => rfl
      | some _ =>
        have := good.settled (by simp [w])
        cases m : q.mode <;> simp_all
    refine ⟨?_, by simp [nw], fun r => good.race (by simpa using r), fun w => good.off ?_⟩
    rotate_left
    · cases m : q.mode <;> simp_all
    simpa [accepted, List.filter_append, nw] using good.winner
  | .accept i, h => by
    simp only [step] at h
    split at h
    · rename_i x found
      split at h
      · simp at h
      · cases h
        have nw := no_winner_of_pending good x (List.mem_of_getElem? found) (by simp_all)
        have empty : accepted q.handIns = [] := by simpa [nw] using good.winner
        refine ⟨?_, fun _ => ⟨settle_leaves_nothing_pending i q.handIns, rfl, rfl⟩, fun _ => rfl, fun _ => rfl⟩
        simpa [found] using settle_accepts_one i q.handIns empty
    · simp at h
  | .reject i, h => by
    simp only [step] at h
    split at h
    · simp at h
    · rename_i p
      have nw : q.winner = none := by
        simp only [pendingAt, Bool.not_eq_true'] at p
        split at p
        · rename_i x found
          exact no_winner_of_pending good x (List.mem_of_getElem? found) (by simpa using p)
        · simp at p
      have empty : accepted q.handIns = [] := by simpa [nw] using good.winner
      split at h <;> cases h
      · exact ⟨by simp [reject_accepts_none i _ empty, nw], by simp [nw], by simp, by simp⟩
      · exact ⟨by simp [reject_accepts_none i _ empty, nw], by simp [nw], good.race, good.off⟩
  | .expire, h => by
    simp only [step] at h
    split at h
    · cases h
      have nw := no_winner_of_open good (by simp_all)
      exact ⟨by simpa [nw] using good.winner, by simp [nw], by simp, by simp⟩
    · split at h <;> cases h
      · have nw := no_winner_of_open good (by simp_all)
        exact ⟨by simpa [nw] using good.winner, by simp [nw], good.race, by simp⟩
      · exact good
  | .withdraw, h => by
    simp only [step] at h
    split at h
    · simp at h
    · rename_i s
      cases h
      have nw := no_winner_of_open good s
      exact ⟨good.winner, by simp [nw], fun _ => rfl, fun _ => rfl⟩

theorem run_good : ∀ (q : Quest) (es : List Event), Good q → Good (run q es)
  | _, [], good => good
  | q, e :: es, good => by
    apply run_good (apply q e) es
    unfold apply
    cases s : step q e with
    | none => exact good
    | some q' => exact step_good good e s

theorem fresh_good (p : Nat) (m : Mode) : Good (fresh p m) :=
  ⟨by simp [fresh, accepted], by simp [fresh], by simp [fresh], by simp [fresh]⟩

/-- A claim or a race ends with one winner at most: the author of the one hand-in the poster accepted. -/
theorem one_winner (p : Nat) (m : Mode) (es : List Event) :
    (accepted (run (fresh p m) es).handIns).length ≤ 1 ∧
    (accepted (run (fresh p m) es).handIns).map (·.by_) = (run (fresh p m) es).winner.toList := by
  have good := run_good _ es (fresh_good p m)
  refine ⟨?_, good.winner⟩
  have := congrArg List.length good.winner
  simp only [List.length_map] at this
  rw [this]; cases (run (fresh p m) es).winner <;> simp

theorem step_keeps_winner {q q' : Quest} (good : Good q) (won : q.winner.isSome) (e : Event) (h : step q e = some q') :
    q'.winner = q.winner ∧ q'.status = .done := by
  obtain ⟨judged, free, done⟩ := good.settled won
  have none_waits : ∀ i, pendingAt i q.handIns = false := by
    intro i
    simp only [pendingAt]
    split
    · rename_i x found
      simpa using judged x (List.mem_of_getElem? found)
    · rfl
  cases e with
  | accept i =>
    simp only [step] at h
    split at h
    · rename_i x found
      simp [judged x (List.mem_of_getElem? found)] at h
    · simp at h
  | reject i => simp [step, none_waits] at h
  | handIn t => cases m : q.mode <;> simp [step, free, done, m] at h
  | take t => simp [step, free, done] at h
  | letGo t => simp [step, free] at h
  | expire => simp [step, done] at h; subst h; exact ⟨rfl, done⟩
  | withdraw => simp [step, done] at h

/-- A finished quest stays done and keeps its winner, whatever comes after. -/
theorem winner_keeps_credit : ∀ (q : Quest) (es : List Event), Good q → q.winner.isSome →
    (run q es).winner = q.winner ∧ (run q es).status = .done
  | q, [], good, won => ⟨rfl, (good.settled won).2.2⟩
  | q, e :: es, good, won => by
    simp only [run, List.foldl_cons]
    unfold apply
    cases s : step q e with
    | none => exact winner_keeps_credit q es good won
    | some q' =>
      have kept := step_keeps_winner good won e s
      have rest := winner_keeps_credit q' es (step_good good e s) (by simpa [kept.1] using won)
      exact ⟨rest.1.trans kept.1, rest.2⟩

/-- A withdrawn quest never goes back on the board to be taken: it stays withdrawn, unless its waiting work is accepted. -/
theorem withdrawn_stays_off {q q' : Quest} (good : Good q) (off : q.status = .withdrawn) (e : Event)
    (h : step q e = some q') : q'.status = .withdrawn ∨ q'.status = .done := by
  have free := good.off off
  cases e with
  | accept i =>
    simp only [step] at h
    split at h
    · split at h
      · simp at h
      · cases h; exact .inr rfl
    · simp at h
  | reject i =>
    simp only [step, free] at h
    split at h
    · simp at h
    · simp at h; subst h; exact .inl off
  | handIn t => simp [step, off] at h
  | take t => simp [step, off] at h
  | letGo t => simp [step, off] at h
  | expire => simp [step, off] at h; subst h; exact .inl off
  | withdraw => simp [step, off] at h; subst h; exact .inl rfl

/-- What the board shows never depends on who posted the quest, after any run of steps. -/
theorem board_ignores_poster (q : Quest) (p : Nat) (es : List Event) :
    view (run { q with poster := p } es) = view (run q es) := by
  suffices ∀ (q : Quest) es, run { q with poster := p } es = { run q es with poster := p } by
    rw [this]; rfl
  intro q es
  induction es generalizing q with
  | nil => rfl
  | cons e es ih =>
    simp only [run, List.foldl_cons] at ih ⊢
    have : apply { q with poster := p } e = { apply q e with poster := p } := by
      cases e <;> simp only [apply, step] <;> (try split) <;> (try split) <;> (try split) <;> (try split) <;> simp_all
    rw [this]; exact ih _

end Guild
