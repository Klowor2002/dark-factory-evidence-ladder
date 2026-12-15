# Evidence-Ladder Factory

**A four-seat agent factory that builds breadth-first up a stage ladder —
and can prove every claim it makes.**

Planner decomposes. Builder builds one stage at a time. Breaker tries to
falsify every claim. Steward runs a deterministic gate, keeps a
hash-chained evidence ledger, and is the only seat allowed to mark a
stage passed. Every claim in the ladder is replayable evidence or it did
not happen.

> **Status: pre-kickoff prep.** The assigned task is secret until
> kick-off, so everything here is deliberately generic: four seat
> mandates, the factory method, and a working steward gate. No
> task-specific design, code, or assumptions exist in this repository
> yet — by design, and enforced by the mandate lint below.

## Run the gate

Stdlib only. No third-party packages, no network needed, no credentials.

```bash
bash steward/gate.sh
```

Expected output (observed at this commit):

```text
== mandate lint ==
PASS mandates/breaker.md
PASS mandates/builder.md
PASS mandates/planner.md
PASS mandates/steward.md
mandate-lint: 4 file(s), 0 violation(s)
== unit tests ==
... (107 tests) ...
Ran 107 tests in <5s
OK
== ledger round-trip ==
APPENDED seq=1 hash=<sha256>
OK ledger verifies: 1 entries, chain intact
== snapshot/rollback drill ==
snapshot <id>: OK
restore byte-identical: OK (3 files vs 3 before)
ledger snapshot+rollback verifies: OK (2 entries)
DRILL PASS
== dispatch dry-run ==
anchored verify count=<n> head=<sha256> errors=0 bare-errors=0
DRYRUN PASS
== smoke probe (demo service, loopback) ==
PASS target http://127.0.0.1:18099/healthz: HTTP 200 ...
GATE PASS
```

Clean-container check (the submission constraint — service must start
from a clean container with **no outbound network**):

```bash
python3 steward/smoke_no_network.py \
  --docker-image python:3.12-alpine \
  --volume "$PWD/examples:/app:ro" \
  --docker-cmd "python3 /app/demo_service.py --port 18081" \
  --port 18081
# PASS docker --network none: healthy under --network none
#   (HTTP 200 via in-container loopback);
#   outbound blocked inside container: OSError: [Errno 101] Network unreachable
```

`examples/demo_service.py` is a stdlib fixture for the harness, **not**
the submission service. The real service is built after kick-off under
the same gate.

## Repository map

| Path | What it is |
|---|---|
| `mandates/` | Generic mandates for Planner / Builder / Breaker / Steward — role, inputs, outputs, evidence duties, repair caps, escalation |
| `FACTORY.md` | Stage-ladder method, hash-chained ledger format, breadth-first rule, snapshot/rollback |
| `steward/mandate_lint.py` | Deterministic lint: flags any task-specific term in a mandate |
| `steward/ledger.py` | Append + verify for the hash-chained evidence ledger |
| `steward/smoke_no_network.py` | Clean-container `--network none` smoke harness (docker + loopback probe modes) |
| `steward/snapshot.py` | Content-addressed tree snapshots: create / verify / restore (tamper-refusing) |
| `steward/rollback_drill.py` | Snapshot → mutate → rollback drill with ledger evidence |
| `steward/dispatch_dryrun.py` | Generic dispatch dry-run: frozen packet → scripted seat returns → cap counting → anchored seal → rollback → generated export checklist, in a temp dir |
| `steward/gate.sh` | One-command gate: lint + tests + ledger round-trip + drill + dispatch dry-run + smoke |
| `tests/` | 107 stdlib unit tests (32 lint, 20 ledger, 21 smoke, 16 snapshot, 1 submission-pack scan, 17 dispatch dry-run) |
| `submission/` | Generic submission-pack skeleton: dispatch packet, video storyboard, PDF outline, export checklist, failure modes |
| `examples/demo_service.py` | Stdlib demo service proving the smoke harness end-to-end |

## How evidence works here

- **Ledger.** Every intake, increment, finding, verdict, snapshot,
  rollback, and escalation is an append-only entry whose hash chains to
  the previous entry. Alter any byte and `verify` fails; appending to a
  broken chain is refused. Bare `verify` proves the present prefix is
  intact — anchor `--expect-count` / `--expect-head` from an independent
  checkpoint to also detect truncation of trailing entries. Format:
  `FACTORY.md`.
- **Gate.** The Steward's verdicts come from commands with exit codes
  and counts, published exactly as observed — including failures. A
  gate that was not run is reported as not run, never as passed.
- **Rollback.** Snapshots are immutable and referenced from the ledger;
  rollback restores one and appends a compensating entry. History is
  never rewritten.
- **Caps.** Each seat has numeric repair caps (e.g. Builder: 3 attempts
  per stage). Exhausting a cap stops the stage and escalates — nobody
  quietly lowers a check to keep moving.

## Submission checklist

| Requirement | Status |
|---|---|
| Public repository | Done — this repo |
| Generic agent mandates (no task-specific detail) | Done — `mandates/`, lint-enforced (`4 file(s), 0 violation(s)`) |
| `FACTORY.md` method document | Done |
| Deterministic steward gate | Done — `bash steward/gate.sh` (107 tests OK) |
| Built service starts from a clean container, no outbound network | Harness done and verified (`--network none` PASS); service itself is built post-kick-off under the same gate |
| Room export / video / PDF | Skeleton done — `submission/` templates (dispatch packet, storyboard, PDF outline, export checklist); artifacts produced during/after the build window from the ledger and gate output |

## Honest state

Pre-kickoff preparation only. The factory method, mandates, and gate are
implemented and tested; the assigned task, its service, the room export,
the video, and the PDF do not exist yet and will be produced inside the
build window under the same ladder.
