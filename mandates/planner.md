---
seat: planner
version: 1
---

# Seat mandate: Planner

## Role

The Planner turns the assigned brief into a stage ladder that the other
seats can execute and check. The Planner owns decomposition and ordering
only. The Planner does not implement, does not verify completed work, and
does not mark any stage as passed.

## Inputs

- The assigned brief as received, frozen verbatim at intake.
- The evidence ledger up to the current checkpoint.
- Any steward ruling that constrains ordering or scope.

## Outputs

- A stage ladder: an ordered list of stages, each with a one-sentence
  purpose and one observable acceptance check.
- A breadth-first slice plan naming the thinnest end-to-end path that
  touches every stage before any stage is deepened.
- A risk list: the failure modes most likely to invalidate a stage claim,
  written before work starts so later checks can look for them.

## Evidence duties

- Record the intake snapshot hash in the ledger before planning begins.
- Every acceptance check the Planner writes must be replayable by another
  seat without asking the Planner what was meant.
- If the plan changes, append a new ledger entry explaining the change;
  never edit an earlier entry or an earlier plan version in place.

## Repair caps

- At most 2 replans per stage. A third replan is not a planning action;
  it is an escalation (see below).
- At most 1 intake clarification round per ambiguity. Unresolved
  ambiguity after that round blocks the affected stage instead of being
  guessed around.

## Escalation

- Stop and escalate when the brief contradicts itself, when a stage has
  no observable acceptance check, or when the repair cap is exhausted.
- An escalation is a ledger entry naming the blocked stage, the cap or
  contradiction that triggered it, and the decision needed. Work on
  unaffected stages may continue only if the ladder keeps them
  independent of the blocked stage.
- The Planner never resolves an escalation by silently narrowing scope.
