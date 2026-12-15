# Video storyboard template

Total runtime at most 5 minutes. Every shot is a room recording of the live
session or of a replayed gate command; nothing is staged after the fact.
Times are elapsed-time targets, and the final shot includes a buffer so the
cut stays inside the limit.

| Shot | Elapsed start | Room-recording shot | On-screen evidence | Narration cue |
|---|---|---|---|---|
| 1 | `[00:00]` | Wide room view opening, then the session opening view | Ledger checkpoint line: count and head | Name the factory, the four seats, and the stage ladder in one breath |
| 2 | `[00:30]` | Planner seat view: the frozen brief and the ladder | Intake entry and snapshot identifier | Show that the brief was frozen before planning began |
| 3 | `[01:00]` | Builder seat view: one dispatch packet, then the increment running | Replay command and its exit status | Keep hands off the controls; let the replay speak |
| 4 | `[02:00]` | Breaker seat view: one finding replayed from its stored input | Probe command, observed result, claim survived or failed | State plainly what was tried and what was observed |
| 5 | `[03:00]` | Steward seat view: full gate run in the terminal | Gate output lines with counts, ending in the gate verdict | Read the counts exactly as printed, including any failure |
| 6 | `[03:45]` | Clean-container run from the export checklist | Pass line for the no-network container mode | Show outbound access blocked from inside the container |
| 7 | `[04:15]` | Freeze view: anchored ledger verify and snapshot verify | Anchored verify line and snapshot identifier | Close with the ledger head that the pack is sealed against |
| 8 | `[04:45]` | Buffer and end card | Total runtime shown as at most 5 minutes | Stop; do not pad the cut |

Recording rules:

- Capture the room recording continuously so cuts between shots stay honest.
  A replay inside a shot is allowed; an edit that removes a failure is not.
- Keep terminal text large enough to read at playback size, and pair each
  shot with captions naming the command shown.
- If a gate, probe, or verify step fails during recording, keep the failure
  in the cut and show the escalation entry that followed it.
- Fill the elapsed-time fields from the final cut, not from this plan.
