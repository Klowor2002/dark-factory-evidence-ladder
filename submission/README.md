# Submission pack skeleton

Reusable template pack for the freeze-and-export stage. Fill every bracketed
field at export time from observed gate and ledger output. Never fill a field
from memory, and never edit a filled copy in place: corrections are new
entries in the ledger.

Contents:

| File | Use |
|---|---|
| `dispatch-packet.md` | One dispatch per stage, per seat, with zero steering |
| `video-storyboard.md` | Shot list for a recording of at most 5 minutes |
| `pdf-outline.md` | Page outline for the written submission |
| `export-checklist.md` | Export steps with the exact proof to capture for each |
| `failure-modes.md` | Detection and recovery for dispatch failure modes |

Method rules that apply to the whole pack:

- Every claim links to a ledger entry, a gate command with its exit status
  and counts, or a snapshot identifier. A claim without that link is removed
  or marked not run.
- Skipped, unavailable, and failed checks are reported as observed. A check
  that was not run is never shown as passed.
- Weights, thresholds, and limits copied from the official rubric at fill
  time replace the bracketed placeholders in `FACTORY.md`. The skeleton ships
  placeholders only.
- The Steward fills and seals the pack. The Breaker reads the filled pack
  and files findings against any claim that lacks replayable evidence.
