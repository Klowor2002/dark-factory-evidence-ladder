#!/usr/bin/env python3
"""Content-addressed tree snapshots + verified restore. Stdlib only.

A snapshot is snapshots/<id>/ holding manifest.json plus payload files
mirroring the source tree. <id> is sha256 over the canonical per-file
manifest (sorted `path\\0sha256\\n` lines), so identical trees share an
id and any payload/manifest edit is detectable by `verify`.
Rollback = restore a verified snapshot into a working tree (mirror:
revert edits, recreate deletions, remove additions) plus a compensating
ledger entry (see steward/rollback_drill.py). The snapshot itself is
never modified by restore; tampered snapshots are refused.
Dirs named .git / __pycache__ and the snapshot store itself are excluded.
Exit: 0 ok, 1 fail, 2 usage/IO error.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

EXCLUDE_DIRS = {".git", "__pycache__"}
MANIFEST_NAME = "manifest.json"
PAYLOAD_NAME = "payload"


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _iter_files(root, exclude_root=None):
    root = Path(root)
    exclude = Path(exclude_root).resolve() if exclude_root else None
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in EXCLUDE_DIRS
            and not (exclude and (Path(dirpath) / d).resolve() == exclude)
        )
        for name in sorted(filenames):
            p = Path(dirpath) / name
            if exclude and p.resolve() == exclude:
                continue
            found.append(p)
    return found


def tree_id(root, exclude_root=None):
    root = Path(root)
    lines = []
    for p in _iter_files(root, exclude_root):
        rel = p.relative_to(root).as_posix()
        lines.append(f"{rel}\0{_sha256_file(p)}\n")
    return hashlib.sha256("".join(sorted(lines)).encode("utf-8")).hexdigest(), lines


def create_snapshot(src, snapshots_dir):
    src = Path(src)
    if not src.is_dir():
        raise FileNotFoundError(f"source not a directory: {src}")
    store = Path(snapshots_dir)
    store.mkdir(parents=True, exist_ok=True)
    sid, _ = tree_id(src, exclude_root=store)
    dest = store / sid
    if dest.exists():
        errors = verify_snapshot(dest)
        if errors:
            raise ValueError(f"snapshot {sid} already exists but does not verify: {errors}")
        return dest
    payload = dest / PAYLOAD_NAME
    payload.mkdir(parents=True)
    entries = []
    for p in _iter_files(src, exclude_root=store):
        rel = p.relative_to(src)
        target = payload / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)
        entries.append({
            "path": rel.as_posix(),
            "sha256": _sha256_file(p),
            "size": p.stat().st_size,
            "mode": oct(p.stat().st_mode & 0o777),
        })
    manifest = {
        "id": sid,
        "created": datetime.now(timezone.utc).isoformat(),
        "files": entries,
    }
    mpath = dest / MANIFEST_NAME
    mpath.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    for item in [mpath, *[e for e in payload.rglob("*") if e.is_file()]]:
        try:
            item.chmod(0o444)
        except OSError:
            pass
    return dest


def _load_manifest(snap_dir):
    mpath = Path(snap_dir) / MANIFEST_NAME
    if not mpath.is_file():
        return None, [f"missing {MANIFEST_NAME}"]
    try:
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return None, [f"unreadable manifest: {e}"]
    if not isinstance(manifest, dict):
        return None, ["manifest is not a JSON object"]
    files = manifest.get("files")
    if not isinstance(files, list) or any(
        not isinstance(f, dict)
        or not isinstance(f.get("path"), str)
        or not isinstance(f.get("sha256"), str)
        for f in files
    ):
        return None, ["malformed manifest: files must be objects with path/sha256"]
    return manifest, []


def verify_snapshot(snap_dir):
    snap = Path(snap_dir)
    manifest, errors = _load_manifest(snap)
    if manifest is None:
        return errors
    payload = snap / PAYLOAD_NAME
    if not payload.is_dir():
        return errors + [f"missing {PAYLOAD_NAME}/ directory"]
    listed = {}
    for e in manifest.get("files", []):
        if e.get("path") in listed:
            errors.append(f"duplicate manifest path: {e.get('path')}")
        listed[e.get("path")] = e
    actual = {}
    for p in _iter_files(payload):
        rel = p.relative_to(payload).as_posix()
        actual[rel] = p
    for rel, entry in listed.items():
        p = actual.get(rel)
        if p is None:
            errors.append(f"missing payload file: {rel}")
        elif _sha256_file(p) != entry.get("sha256"):
            errors.append(f"payload hash mismatch: {rel} (snapshot altered)")
        elif p.stat().st_size != entry.get("size"):
            errors.append(f"payload size mismatch: {rel}")
    for rel in sorted(set(actual) - set(listed)):
        errors.append(f"unexpected payload file: {rel}")
    lines = [f"{entry.get('path')}\0{entry.get('sha256')}\n" for entry in manifest.get("files", [])]
    recomputed = hashlib.sha256("".join(sorted(lines)).encode("utf-8")).hexdigest()
    if manifest.get("id") != recomputed:
        errors.append("manifest id does not recompute (manifest altered)")
    if snap.name != recomputed:
        errors.append("snapshot directory name does not match recomputed id")
    return errors


def restore_snapshot(snap_dir, dest):
    snap = Path(snap_dir).resolve()
    dest = Path(dest).resolve()
    errors = verify_snapshot(snap)
    if errors:
        raise ValueError("refusing to restore tampered snapshot: " + "; ".join(errors))
    if dest == snap or snap in dest.parents:
        raise ValueError("destination is inside the snapshot (snapshots are immutable)")
    if dest in snap.parents:
        raise ValueError("snapshot is inside destination (restore would delete it)")
    manifest, _ = _load_manifest(snap)
    payload = snap / PAYLOAD_NAME
    dest.mkdir(parents=True, exist_ok=True)
    keep = set()
    for entry in manifest["files"]:
        rel = Path(entry["path"])
        keep.add(rel.as_posix())
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() or target.is_symlink():
            try:
                target.chmod(0o644)
            except OSError:
                pass
            target.unlink()
        shutil.copy2(payload / rel, target)
        try:
            mode = int(entry.get("mode", "0o644"), 8)
        except (TypeError, ValueError):
            mode = 0o644
        target.chmod(mode | 0o200)
    for p in sorted(_iter_files(dest, exclude_root=snap), reverse=True):
        if p.relative_to(dest).as_posix() not in keep:
            p.unlink()
    for dirpath, dirnames, _ in os.walk(dest, topdown=False):
        for d in dirnames:
            dp = Path(dirpath) / d
            if d in EXCLUDE_DIRS or not dp.is_dir() or any(dp.iterdir()):
                continue
            dp.rmdir()
    return dest


def list_snapshots(snapshots_dir):
    store = Path(snapshots_dir)
    if not store.is_dir():
        return []
    return sorted(p for p in store.iterdir() if p.is_dir())


def main(argv=None):
    ap = argparse.ArgumentParser(description="Snapshot create/verify/restore")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pc = sub.add_parser("create")
    pc.add_argument("--src", required=True)
    pc.add_argument("--snapshots", required=True)
    pv = sub.add_parser("verify")
    pv.add_argument("--snapshot", required=True)
    pr = sub.add_parser("restore")
    pr.add_argument("--snapshot", required=True)
    pr.add_argument("--dest", required=True)
    pl = sub.add_parser("list")
    pl.add_argument("--snapshots", required=True)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "create":
            dest = create_snapshot(args.src, args.snapshots)
            print(f"SNAPSHOT {dest.name}")
            return 0
        if args.cmd == "verify":
            errors = verify_snapshot(args.snapshot)
            if errors:
                for e in errors:
                    print(f"FAIL {e}")
                return 1
            print(f"OK snapshot verifies: {Path(args.snapshot).name}")
            return 0
        if args.cmd == "restore":
            restore_snapshot(args.snapshot, args.dest)
            print(f"RESTORED {Path(args.snapshot).name} -> {args.dest}")
            return 0
        for snap in list_snapshots(args.snapshots):
            errors = verify_snapshot(snap)
            print(f"{'OK' if not errors else 'FAIL'} {snap.name}")
        return 0
    except (ValueError, OSError) as e:
        print(f"FAIL {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
