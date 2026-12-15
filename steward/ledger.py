#!/usr/bin/env python3
"""Hash-chained evidence ledger: append + verify. Stdlib only.

Entry (one JSON object per line):
  seq, ts, seat, stage, event, summary, prev_hash, hash
hash = sha256(canonical_json(entry without hash)); canonical = sorted
keys, compact separators. Genesis prev_hash is 64 zeros.
History is append-only: rollback appends a compensating entry, never edits.
Bare verify proves the present prefix is intact; it cannot detect
dropping trailing entries (any prefix is a valid chain). Anchor the
expected count/head from an independent checkpoint (--expect-count /
--expect-head) to detect truncation.
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

GENESIS_PREV = "0" * 64
FIELDS = ("seq", "ts", "seat", "stage", "event", "summary", "prev_hash")
ALLOWED_SEATS = ("planner", "builder", "breaker", "steward")
ALLOWED_EVENTS = (
    "intake", "plan", "increment", "finding", "verdict",
    "snapshot", "rollback", "escalation", "gate",
)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def entry_hash(entry_without_hash):
    return hashlib.sha256(canonical(entry_without_hash)).hexdigest()


def read_entries(path):
    p = Path(path)
    if not p.exists():
        return []
    entries = []
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError as e:
            raise ValueError(f"line {i}: invalid JSON: {e}") from e
    return entries


def verify_entries(entries, expected_count=None, expected_head=None):
    errors = []
    prev_hash = GENESIS_PREV
    allowed = set(FIELDS) | {"hash"}
    for idx, e in enumerate(entries, 1):
        if not isinstance(e, dict):
            errors.append(f"entry {idx}: not a JSON object")
            continue
        for f in FIELDS + ("hash",):
            if f not in e:
                errors.append(f"entry {idx}: missing field {f!r}")
        for extra in sorted(set(e) - allowed):
            errors.append(f"entry {idx}: unexpected field {extra!r}")
        if "seat" in e and e.get("seat") not in ALLOWED_SEATS:
            errors.append(f"entry {idx}: seat {e.get('seat')!r} not in allowed seats")
        if "event" in e and e.get("event") not in ALLOWED_EVENTS:
            errors.append(f"entry {idx}: event {e.get('event')!r} not in allowed events")
        if isinstance(e.get("seq"), bool) or e.get("seq") != idx:
            errors.append(f"entry {idx}: seq {e.get('seq')!r} != expected {idx}")
        if e.get("prev_hash") != prev_hash:
            errors.append(f"entry {idx}: prev_hash mismatch (chain link broken)")
        body = {f: e.get(f) for f in FIELDS}
        if e.get("hash") != entry_hash(body):
            errors.append(f"entry {idx}: hash does not recompute (content altered)")
        prev_hash = e.get("hash", "")
    if expected_count is not None and len(entries) != expected_count:
        errors.append(f"expected {expected_count} entries, found {len(entries)} (possible truncation)")
    if expected_head is not None:
        last = entries[-1] if entries else None
        head = last.get("hash") if isinstance(last, dict) else GENESIS_PREV
        if head != expected_head:
            errors.append("head hash mismatch (possible truncation)")
    return errors


def append_entry(path, seat, stage, event, summary, ts=None):
    if seat not in ALLOWED_SEATS:
        raise ValueError(f"seat {seat!r} not in allowed seats")
    if event not in ALLOWED_EVENTS:
        raise ValueError(f"event {event!r} not in allowed events")
    entries = read_entries(path)
    errors = verify_entries(entries)
    if errors:
        raise ValueError("refusing to append to a ledger that does not verify: " + "; ".join(errors))
    body = {
        "seq": len(entries) + 1,
        "ts": ts or datetime.now(timezone.utc).isoformat(),
        "seat": seat,
        "stage": stage,
        "event": event,
        "summary": summary,
        "prev_hash": entries[-1]["hash"] if entries else GENESIS_PREV,
    }
    entry = dict(body)
    entry["hash"] = entry_hash(body)
    prefix = ""
    p = Path(path)
    if p.exists() and p.stat().st_size > 0:
        with open(p, "rb") as fh:
            fh.seek(-1, 2)
            if fh.read(1) != b"\n":
                prefix = "\n"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(prefix + json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n")
    return entry


def verify_path(path, expected_count=None, expected_head=None):
    if not Path(path).exists():
        raise FileNotFoundError(f"ledger not found: {path}")
    entries = read_entries(path)
    return entries, verify_entries(entries, expected_count=expected_count, expected_head=expected_head)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Hash-chained evidence ledger")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pa = sub.add_parser("append")
    pa.add_argument("--ledger", required=True)
    pa.add_argument("--seat", required=True)
    pa.add_argument("--stage", required=True)
    pa.add_argument("--event", required=True)
    pa.add_argument("--summary", required=True)
    pa.add_argument("--ts", default=None, help="timestamp override (tests/determinism)")
    pv = sub.add_parser("verify")
    pv.add_argument("--ledger", required=True)
    pv.add_argument("--expect-count", type=int, default=None, help="anchor: fail unless exactly N entries (detects truncation)")
    pv.add_argument("--expect-head", default=None, help="anchor: fail unless head hash matches (detects truncation)")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "append":
            e = append_entry(args.ledger, args.seat, args.stage, args.event, args.summary, args.ts)
            print(f"APPENDED seq={e['seq']} hash={e['hash']}")
            return 0
        entries, errors = verify_path(args.ledger, expected_count=args.expect_count, expected_head=args.expect_head)
    except (ValueError, OSError) as ex:
        print(f"FAIL ledger error: {ex}")
        return 1
    if errors:
        for err in errors:
            print(f"FAIL {err}")
        print(f"ledger-verify: {len(entries)} entries, {len(errors)} error(s)")
        return 1
    print(f"OK ledger verifies: {len(entries)} entries, chain intact")
    return 0


if __name__ == "__main__":
    sys.exit(main())
