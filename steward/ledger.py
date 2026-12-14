#!/usr/bin/env python3
"""Hash-chained evidence ledger: append + verify. Stdlib only.

Entry (one JSON object per line):
  seq, ts, seat, stage, event, summary, prev_hash, hash
hash = sha256(canonical_json(entry without hash)); canonical = sorted
keys, compact separators. Genesis prev_hash is 64 zeros.
History is append-only: rollback appends a compensating entry, never edits.
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

GENESIS_PREV = "0" * 64
FIELDS = ("seq", "ts", "seat", "stage", "event", "summary", "prev_hash")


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


def verify_entries(entries):
    errors = []
    prev_hash = GENESIS_PREV
    for idx, e in enumerate(entries, 1):
        for f in FIELDS + ("hash",):
            if f not in e:
                errors.append(f"entry {idx}: missing field {f!r}")
        if e.get("seq") != idx:
            errors.append(f"entry {idx}: seq {e.get('seq')!r} != expected {idx}")
        if e.get("prev_hash") != prev_hash:
            errors.append(f"entry {idx}: prev_hash mismatch (chain link broken)")
        body = {f: e.get(f) for f in FIELDS}
        if e.get("hash") != entry_hash(body):
            errors.append(f"entry {idx}: hash does not recompute (content altered)")
        prev_hash = e.get("hash", "")
    return errors


def append_entry(path, seat, stage, event, summary, ts=None):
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
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n")
    return entry


def verify_path(path):
    entries = read_entries(path)
    return entries, verify_entries(entries)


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
    args = ap.parse_args(argv)
    try:
        if args.cmd == "append":
            e = append_entry(args.ledger, args.seat, args.stage, args.event, args.summary, args.ts)
            print(f"APPENDED seq={e['seq']} hash={e['hash']}")
            return 0
        entries, errors = verify_path(args.ledger)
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
