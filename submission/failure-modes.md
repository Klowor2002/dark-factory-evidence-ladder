# Dispatch failure modes

Generic failure handling for one frozen dispatch. Each mode names how
the failure is detected, the state work is left in, and the recovery
the method allows. Recovery never edits history, never lowers a
check, and never adds steering to a dispatch already sent.

| Failure mode | Detection | State left behind | Recovery | Evidence left behind |
|---|---|---|---|---|
| Seat timeout | The stated bound expires with no return envelope to validate | No increment applied; the stage is not passed; no verdict entry | Append one escalation entry and stop. Work resumes only under a new packet. The next dispatch-side entry is the escalation, not a steering prompt | Ledger escalation entry naming the packet, the attempt count, and the bound that expired |
| Malformed return | Strict envelope validation fails: a required key is absent, an unexpected key is present, a value has the wrong type, the packet identifier or frozen packet hash is not echoed, the seat or stage does not echo the packet, or an increment path escapes the working tree. A seat that raises instead of returning lands here too | No increment applied; the stage is not passed. A malformed envelope is never repaired by editing it | Escalate at once, without spending further attempts. A correction is a new packet plus a ledger entry naming the change | Ledger escalation entry carrying the validation errors, exactly as observed |
| Ledger tamper | Bare verify fails on hash, sequence, or chain-link checks; an anchored verify against an independently held count and head also catches truncation of trailing entries. Appending to a chain that does not verify is refused | Claims depending on the broken chain are invalid until resolved; sealing stops | Stop and escalate. History is never edited, reordered, or truncated to make verify pass. Resolution is written as new entries against a verified checkpoint | Verify output with entry count and error lines, plus the escalation entry |
| Snapshot missing or failing verify | The snapshot directory is absent, or the manifest or payload is absent, or snapshot verify reports a missing payload entry, a hash mismatch, an unexpected payload entry, a duplicate manifest path, or an identifier that does not recompute | Restore is refused and the working tree is left untouched. No rollback is claimed | Escalate, naming the snapshot sought. Roll back only to an earlier snapshot that verifies. If no snapshot verifies, the affected stage stays frozen until a ruling is written into the ledger | Ledger escalation entry naming the snapshot sought, plus the snapshot verify output |

Rules that hold across every row:

- A failed or missing check is written into the ledger as observed,
  with its result. A check that was not run is never shown as passed.
- The frozen packet hash is the anchor for return validation: a
  return that echoes a different packet, or a packet changed after
  dispatch, is malformed by definition.
- Anchored verify needs count and head values held outside the
  ledger file itself. A bare verify alone cannot detect truncation
  of trailing entries, because any surviving prefix is a valid chain.
- Rollback restores only a snapshot that verifies, and appends a
  compensating rollback entry. Snapshot stores are never edited to
  make a restore succeed.
