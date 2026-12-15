# Seat dispatch packet template

Copy this packet once per dispatch. A packet carries exactly one dispatch
to exactly one seat for exactly one stage. After dispatch, the packet is
frozen: no steering, no hints, and no mid-stage corrections are added to it.
A correction is a new packet plus a ledger entry naming the change.

## Packet header

| Field | Value |
|---|---|
| Packet identifier | `[packet-id]` |
| Stage | `[stage-id]` |
| Seat | planner / builder / breaker / steward (delete the others) |
| Ledger checkpoint at dispatch | `[ledger-count]` entries, head `[head-hash]` |
| Intake snapshot | `[snapshot-id]` |
| Repair cap for this dispatch | `[cap-value]` attempts, then escalate |
| Dispatch timestamp | `[date-time]` |

## Frozen inputs

Attach or name each input by snapshot identifier or ledger entry. Do not
paste a changing working copy into the packet.

- Brief, frozen verbatim: `[intake-entry-or-snapshot]`
- Stage definition and acceptance check: `[stage-definition-ref]`
- Latest ledger checkpoint: `[checkpoint-ref]`
- Prior findings the seat must answer: `[finding-refs-or-none]`

## The single dispatch

State the work in one block. Name the observable acceptance check and the
exact replay command. Leave implementation choices to the seat inside its
mandate.

```text
[one-dispatch-text]
Acceptance check: [replayable-observable-check]
Replay command: [exact-command]
Evidence required on return: [evidence-list]
```

## No-steering attestation

- [ ] This packet was sent once, with no follow-up prompt for this stage.
- [ ] No hint, correction, or scope change was sent after dispatch.
- [ ] If the seat stalls or the cap is exhausted, the next message is an
      escalation ledger entry, not a steering prompt.

## Return envelope

The seat returns evidence, never a self-verdict beyond its mandate.

| Field | Value |
|---|---|
| Commands run, with exit statuses and counts | `[commands-and-results]` |
| Snapshot identifier for the increment | `[snapshot-id]` |
| Findings answered or raised | `[finding-refs-or-none]` |
| Result not run, if any, with the reason | `[not-run-or-none]` |
| Escalation entry, if the cap was exhausted | `[ledger-entry-or-none]` |

## Escalation path

Stop and escalate to the Steward when the acceptance check cannot be
replayed, when the repair cap is exhausted, or when evidence is missing.
The escalation is one ledger entry naming the stage, the attempts made,
and the decision needed. Work resumes only under a new packet.
