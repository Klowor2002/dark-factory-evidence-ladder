# PDF outline template

Written submission built only from the sealed pack: gate output, ledger,
snapshots, and the export checklist. Page targets are placeholders; keep the
order and keep every section tied to evidence.

| Section | Page target | Contents | Evidence source |
|---|---|---|---|
| Cover | `[pages]` | Title, stage reached, ledger head at sealing, snapshot identifier | Ledger anchored verify |
| 1. Factory method | `[pages]` | Four seats, stage ladder, breadth-first rule, repair caps | `FACTORY.md`, `mandates/` |
| 2. Ladder evidence index | `[pages]` | One row per stage: acceptance check, verdict, ledger entry | Ledger entries per stage |
| 3. Gate results | `[pages]` | Exact gate command, exit status, and counts as observed | Full gate run output |
| 4. Ledger integrity | `[pages]` | Anchored verify command, count, and head; tamper cases that fail verify | `steward/ledger.py` output |
| 5. Snapshot and rollback | `[pages]` | Snapshot identifier, drill result, rollback entries | Snapshot verify output, drill output |
| 6. Clean-container proof | `[pages]` | Start command, image identifier, pass line, outbound-blocked line | No-network smoke output |
| 7. Rubric self-score | `[pages]` | Placeholder weights replaced by official weights, score per row, evidence link per row | `FACTORY.md` rubric template |
| 8. Export inventory | `[pages]` | Transcript export, usage record export, video file, this document | `export-checklist.md` |
| 9. Open escalations and limits | `[pages]` | Any escalation still open, any check not run and the reason | Ledger escalation entries |
| Appendix: replay commands | `[pages]` | Every command in sections 3 to 6, copyable verbatim | Gate and checklist output |

Rules:

- Quote gate and verify output exactly as observed, with counts.
- A missing or skipped check appears in section 9 with its reason. It is
  never omitted to make a section look complete.
- The Steward signs off the sealed pack in the ledger after the Breaker has
  read the draft and filed findings against unsupported claims.
