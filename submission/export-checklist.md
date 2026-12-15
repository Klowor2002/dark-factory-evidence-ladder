# Export checklist template

Reusable export method for the freeze stage. Run the steps in order, capture
the observed output for each step, and append a ledger entry for every
artifact. The Steward seals the pack only when every step is checked or is
reported as not run with the reason.

| # | Step | Capture |
|---|---|---|
| 1 | Full gate run with `bash steward/gate.sh` | Exit status, test counts per file, and the final gate line, exactly as printed |
| 2 | Mandate lint on every mandate file | Lint summary line showing the file count and violation count |
| 3 | Anchored ledger verify with count and head from an independent checkpoint | Verify command shape in `FACTORY.md`, exit status, and entry count |
| 4 | Snapshot verify for the sealing snapshot | Snapshot identifier and the verify pass line |
| 5 | Room transcript export | Exported transcript file name, size, and hash, recorded in a ledger entry |
| 6 | Usage record export | Usage record file name, size, and hash, recorded in a ledger entry |
| 7 | Clean-container no-network proof | Start command, image identifier, pass line, and outbound-blocked line from the smoke harness in `FACTORY.md` |
| 8 | Video cut from `video-storyboard.md` | Final runtime at most 5 minutes, stated from the finished file |
| 9 | Written submission from `pdf-outline.md` | Section list present, with section 9 limits stated honestly |
| 10 | Rubric self-score from `FACTORY.md` | Official weights copied in, one evidence link per row |
| 11 | File inventory of the pack | Pack file list with sizes and hashes, no stray working copies |
| 12 | Credential-material scan of the pack | Mandate lint result plus a scan showing no credential assignment lines |

Sealing rules:

- Step order matters: the anchored ledger verify in step 3 uses the count
  and head checkpointed before export begins, so truncation of trailing
  entries fails the seal instead of passing silently.
- The clean-container proof in step 7 must come from a fresh container with
  outbound access disabled. A loopback-only pass on the host machine is a
  different claim and is labelled as such.
- Any step that is unavailable, skipped, or failed is written into the
  ledger as observed, with its exit status. The pack is sealed with that
  statement included, never with the step quietly dropped.
- After sealing, history is never edited. A correction is a new ledger
  entry, a new snapshot, and a re-export of the affected artifact.
