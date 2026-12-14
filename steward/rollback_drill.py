#!/usr/bin/env python3
"""Snapshot/rollback drill: snapshot a tree, mutate it, roll back, prove
byte-identical restore, and record snapshot+rollback in the ledger.
Stdlib only. Exit 0 = drill passed, 1 = drill failed.
"""
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger import append_entry, verify_path  # noqa: E402
from snapshot import create_snapshot, restore_snapshot, verify_snapshot  # noqa: E402

ORIGINALS = {
    "a.txt": b"alpha\n",
    "sub/b.txt": b"bravo\n",
    "sub/deep/c.bin": bytes(range(256)),
}


def _hashes(root):
    root = Path(root)
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*")) if p.is_file()
    }


def run_drill(base=None):
    """Returns (ok, lines). Creates its own layout under base (or a temp dir)."""
    lines = []
    owns_base = base is None
    base = Path(tempfile.mkdtemp(prefix="rollback-drill-")) if owns_base else Path(base)
    try:
        work = base / "work"
        store = base / "snapshots"
        ledger = base / "evidence.jsonl"
        for rel, data in ORIGINALS.items():
            target = work / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        before = _hashes(work)

        snap = create_snapshot(work, store)
        errors = verify_snapshot(snap)
        lines.append(f"snapshot {snap.name}: {'OK' if not errors else 'FAIL ' + '; '.join(errors)}")
        if errors:
            return False, lines
        append_entry(ledger, "steward", "drill", "snapshot",
                     f"snapshot {snap.name}", ts="2026-01-01T00:00:00+00:00")

        (work / "a.txt").write_bytes(b"tampered\n")
        (work / "sub" / "b.txt").unlink()
        (work / "extra.txt").write_bytes(b"should be removed\n")
        (work / "sub" / "deep" / "c.bin").write_bytes(b"\x00\x01")

        restore_snapshot(snap, work)
        after = _hashes(work)
        ok = after == before
        lines.append(f"restore byte-identical: {'OK' if ok else 'FAIL'} "
                     f"({len(after)} files vs {len(before)} before)")
        if not ok:
            lines.append(f"before={sorted(before)} after={sorted(after)}")
            return False, lines

        append_entry(ledger, "steward", "drill", "rollback",
                     f"rolled back to snapshot {snap.name}",
                     ts="2026-01-01T00:01:00+00:00")
        entries, errors = verify_path(ledger)
        ok = not errors and [e["event"] for e in entries] == ["snapshot", "rollback"]
        lines.append(f"ledger snapshot+rollback verifies: {'OK' if ok else 'FAIL ' + '; '.join(errors)} "
                     f"({len(entries)} entries)")
        return ok, lines
    except (ValueError, OSError) as e:
        lines.append(f"FAIL drill error: {e}")
        return False, lines
    finally:
        if owns_base:
            shutil.rmtree(base, ignore_errors=True)


def main(argv=None):
    ok, lines = run_drill()
    for line in lines:
        print(line)
    print("DRILL PASS" if ok else "DRILL FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
