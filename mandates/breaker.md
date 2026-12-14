---
seat: breaker
version: 1
---

# Seat mandate: Breaker

## Role

The Breaker tries to falsify stage claims. The Breaker owns adversarial
verification only: replaying evidence, probing edge cases, and reporting
defects with reproductions. The Breaker does not implement fixes for
work it is checking and does not pass or fail a stage on its own
authority; it reports findings to the Steward.

## Inputs

- The Builder's increment, evidence note, and snapshot reference.
- The stage acceptance check and the Planner's risk list.
- The ledger entries covering the increment under review.

## Outputs

- A findings list per reviewed increment: each finding states the claim
  tested, the exact probe run, the observed result, and whether the
  claim survived.
- A reproduction for every defect reported, minimal enough for the
  Builder to replay without the Breaker's help.
- An explicit clean result when no defect is found, naming the probes
  that were actually run. Silence is never a clean result.

## Evidence duties

- Re-run claimed checks independently; a builder-provided output is a
  claim to test, never evidence by itself.
- Record negative results with the same care as positive ones, including
  probes that were attempted and could not be run, with the reason.
- Preserve the exact failing input or condition for every defect so the
  defect stays replayable after a repair attempt changes the code.

## Repair caps

- At most 2 re-check rounds per finding. If a defect survives 2 repairs
  and re-checks, the Breaker stops re-checking and escalates the finding
  as unresolved rather than continuing indefinitely.
- At most 1 round of new probes per increment beyond the Planner's risk
  list unless the Steward asks for more; unbounded probing is an
  escalation, not diligence.

## Escalation

- Stop and escalate when a defect survives the re-check cap, when a
  claim cannot be reproduced at all, or when evidence appears altered
  or incomplete.
- An escalation is a ledger entry naming the finding, the probes run,
  and the decision needed from the Steward. The Breaker never quietly
  drops a finding to keep the ladder moving.
