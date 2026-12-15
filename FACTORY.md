# FACTORY.md — stage-ladder method

Normative method for the four-seat factory. Seat mandates in `mandates/`
are the normative per-seat rules; this file is the shared method they
operate under. Tooling in `steward/` (stdlib only) enforces the parts
that can be made deterministic.

## Seats

| Seat | Owns | Never does |
|---|---|---|
| Planner (`mandates/planner.md`) | Decomposition, ladder, acceptance checks | Implement, verify, pass a stage |
| Builder (`mandates/builder.md`) | One stage increment at a time | Self-verify, pass own work, weaken checks |
| Breaker (`mandates/breaker.md`) | Adversarial replay and probes | Fix work it checks, pass/fail stages |
| Steward (`mandates/steward.md`) | Gate verdicts, ledger, snapshots, rollback | Author gated work, waive a gate result |

## Stage ladder

Stages are generic; the assigned brief instantiates them at kick-off.
No stage is passed until its acceptance check is observed by the gate
and recorded by the Steward.

| Stage | Purpose | Exit evidence |
|---|---|---|
| S0 Intake & freeze | Freeze the brief verbatim; hash the snapshot | Ledger intake entry with snapshot hash |
| S1 Breadth slice | Thinnest end-to-end path through every stage | Runnable demonstration from a clean start |
| S2 Depth hardening | Deepen each slice to its acceptance check | Builder evidence note + gate verdict per increment |
| S3 Adversarial pass | Breaker tries to falsify every S2 claim | Findings list with reproductions; clean results named |
| S4 Freeze & export | Final gate run, snapshot, submission artifacts | Steward verdict, final snapshot, verified ledger |

## Breadth-first rule

Every stage receives a thin, runnable slice before any stage is
deepened. Concretely:

1. S1 must touch all later stages' surfaces thinly before S2 deepens any
   one of them.
2. A stage may not be marked passed on partial surface coverage while a
   later stage has no slice at all.
3. Depth work on stage *n* stops if it starves the breadth slice of a
   later stage; the Planner re-sequences and records the change in the
   ledger.

## Evidence ledger (hash-chained, append-only)

One JSON object per line. Fields:

| Field | Meaning |
|---|---|
| `seq` | 1-based monotonic position |
| `ts` | ISO-8601 timestamp of the entry |
| `seat` | `planner` \| `builder` \| `breaker` \| `steward` |
| `stage` | Ladder stage the entry concerns |
| `event` | `intake` \| `plan` \| `increment` \| `finding` \| `verdict` \| `snapshot` \| `rollback` \| `escalation` \| `gate` |
| `summary` | One-line human-readable claim |
| `prev_hash` | Hash of the previous entry; genesis is 64 zeros |
| `hash` | `sha256(canonical_json(entry without hash))` |

Canonical JSON: sorted keys, compact separators (`",""` / `":"`),
UTF-8. Hashing and verification are implemented identically in
`steward/ledger.py`.

```bash
python3 steward/ledger.py append --ledger evidence.jsonl \
  --seat steward --stage s1 --event verdict --summary "stage passed"
python3 steward/ledger.py verify --ledger evidence.jsonl
# OK ledger verifies: N entries, chain intact
python3 steward/ledger.py verify --ledger evidence.jsonl --expect-count N --expect-head <hash>
```

Rules:

- Append-only. Corrections are new compensating entries; history is
  never edited, reordered, or truncated.
- Bare `verify` proves the present prefix is intact; any prefix is a
  valid chain, so dropping trailing entries is only detectable against
  an independently anchored `--expect-count` / `--expect-head`.
- Verifying a missing ledger file fails; entries with unexpected
  fields fail. Seat and event values outside the tables above fail
  verify. Appending to a ledger that does not verify is refused.
- A broken chain invalidates dependent claims until the Steward
  resolves it by escalation (see `mandates/steward.md`).

## Snapshot / rollback

- A snapshot is an immutable reference (content hash of the tree at a
  point in time) recorded in a `snapshot` ledger entry.
  `steward/snapshot.py` implements this: content-addressed snapshots
  with per-file hashes, `verify` (tampered payload/manifest and
  smuggled files are detected), and mirror `restore` (reverts edits,
  recreates deletions, removes additions; refuses tampered snapshots
  and any destination inside / containing the snapshot).
- Rollback = Steward restores the referenced snapshot and appends a
  `rollback` entry naming the snapshot and the authorising verdict.
  `steward/rollback_drill.py` exercises the full loop (snapshot,
  mutate, restore, byte-identical check, ledger entries) and runs
  in the gate.
- Rollback never edits the snapshot or the ledger. Rolling forward
  after a rollback is new work under the Builder's repair caps, with
  new evidence.

## The steward gate

One command runs every deterministic check (`bash steward/gate.sh`):

1. **Mandate lint** — `steward/mandate_lint.py` over `mandates/`:
   required sections, numeric repair caps, and zero task-specific
   terms (domains, stacks, dates, endpoints, credential material,
   task-shaped quantities).
2. **Unit tests** — `tests/` (stdlib `unittest`): lint fixtures,
   ledger tamper detection, smoke probes, snapshot tests, the
   generic submission-pack scan, and dispatch dry-run cases.
3. **Ledger round-trip** — append + anchored verify on a scratch ledger.
4. **Snapshot/rollback drill** — `steward/rollback_drill.py`.
5. **Dispatch dry-run** — `steward/dispatch_dryrun.py`: one frozen
   packet through intake snapshot, scripted seat returns, repair-cap
   counting, anchored seal, rollback, and generated export checklist
   in a temp dir. Failure handling: `submission/failure-modes.md`.
6. **Smoke probe** — `steward/smoke_no_network.py` against the demo
   service on loopback.

Clean-container mode (the submission constraint: start from a clean
container with no outbound network):

```bash
python3 steward/smoke_no_network.py \
  --docker-image <image> --docker-cmd "<start command>" --port <port> \
  [--volume HOST:CONT]... [--health-path /healthz]
```

The container runs with `--network none`; health is probed over the
in-container loopback via `docker exec` (host port publishing cannot
reach a `--network none` container), and an outbound connect from
inside the container must fail. A start command that exits nonzero
or names a missing entrypoint is reported fast with its container
logs, instead of burning the whole health timeout (`--timeout`).
If the docker daemon or image is unavailable the harness exits `2`
(unavailable) — never a silent pass.

## Repair caps (summary; mandates are normative)

| Seat | Cap |
|---|---|
| Planner | 2 replans per stage; 1 clarification round per ambiguity |
| Builder | 3 repair attempts per stage, then escalate |
| Breaker | 2 re-check rounds per finding; 1 extra probe round per increment |
| Steward | 2 identical gate re-runs per verdict; 0 self-repairs |

Exhausting a cap is an escalation: work on the affected stage stops,
the escalation is recorded in the ledger, and no dependent stage may
be marked passed until the Steward resolves it.

## Rubric self-score template (submission)

Filled at freeze-and-export time from the sealed pack in `submission/`.
This skeleton ships placeholders only: the weights below are bracketed
fields to be replaced verbatim with the official rubric weights at fill
time. Do not invent weights, and do not carry the placeholder groupings
into a scored claim.

| Group | Criterion row | Weight | Score | Evidence link | Challenger note |
|---|---|---|---|---|---|
| Factory-style | `[criterion-a]` | `[weight-a]` | `[score-a]` | `[ledger-entry]` / `[gate-output-ref]` | `[breaker-note-or-none]` |
| Factory-style | `[criterion-b]` | `[weight-b]` | `[score-b]` | `[ledger-entry]` / `[snapshot-ref]` | `[breaker-note-or-none]` |
| Exposure-style | `[criterion-c]` | `[weight-c]` | `[score-c]` | `[export-artifact-ref]` | `[breaker-note-or-none]` |
| Exposure-style | `[criterion-d]` | `[weight-d]` | `[score-d]` | `[replay-command-ref]` | `[breaker-note-or-none]` |
| Total |  | `[weight-total]` | `[score-total]` | Sealed ledger head `[head-hash]` |  |

Rules:

- The Steward scores a row only with an evidence link that a reader can
  replay without asking the author what was meant.
- The Breaker challenges every row whose evidence link is missing. A
  challenged row is rescored from replayed evidence or left unscored and
  reported as such, never inferred.
- Weights must sum as the official rubric states. If the official rubric
  is not available at fill time, the table stays unfilled and the pack
  says so.
- The completed table is quoted in the written submission (see
  `submission/pdf-outline.md`, section 7) and sealed in the ledger.
