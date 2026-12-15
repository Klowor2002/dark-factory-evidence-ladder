import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "steward"))
import snapshot as snap_mod  # noqa: E402
from rollback_drill import run_drill  # noqa: E402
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
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".git" not in p.parts
    }


class TestSnapshot(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.base = Path(self.dir.name)
        self.work = self.base / "work"
        self.store = self.base / "snapshots"
        for rel, data in ORIGINALS.items():
            target = self.work / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

    def tearDown(self):
        self.dir.cleanup()

    def test_create_and_verify(self):
        snap = create_snapshot(self.work, self.store)
        self.assertEqual(verify_snapshot(snap), [])
        manifest = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["id"], snap.name)
        self.assertEqual({f["path"] for f in manifest["files"]}, set(ORIGINALS))

    def test_restore_reverts_edit_delete_and_addition(self):
        snap = create_snapshot(self.work, self.store)
        (self.work / "a.txt").write_bytes(b"tampered\n")
        (self.work / "sub" / "b.txt").unlink()
        (self.work / "extra.txt").write_bytes(b"remove me\n")
        (self.work / "sub" / "deep" / "c.bin").write_bytes(b"\x00")
        restore_snapshot(snap, self.work)
        restored = {rel: (self.work / rel).read_bytes() for rel in ORIGINALS}
        self.assertEqual(restored, ORIGINALS)
        self.assertFalse((self.work / "extra.txt").exists())

    def test_same_tree_same_id(self):
        first = create_snapshot(self.work, self.store)
        second = create_snapshot(self.work, self.store)
        self.assertEqual(first, second)
        self.assertEqual(len(list(self.store.iterdir())), 1)

    def test_different_tree_different_id(self):
        first = create_snapshot(self.work, self.store)
        (self.work / "a.txt").write_bytes(b"changed\n")
        second = create_snapshot(self.work, self.store)
        self.assertNotEqual(first.name, second.name)

    def test_tampered_payload_detected_and_restore_refused(self):
        snap = create_snapshot(self.work, self.store)
        payload = snap / "payload" / "a.txt"
        payload.chmod(0o644)
        payload.write_bytes(b"evil\n")
        errors = verify_snapshot(snap)
        self.assertTrue(any("payload hash mismatch" in e for e in errors), errors)
        with self.assertRaises(ValueError):
            restore_snapshot(snap, self.base / "elsewhere")

    def test_tampered_manifest_detected(self):
        snap = create_snapshot(self.work, self.store)
        mpath = snap / "manifest.json"
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
        manifest["files"][0]["sha256"] = "0" * 64
        mpath.chmod(0o644)
        mpath.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
        self.assertTrue(verify_snapshot(snap))

    def test_duplicate_manifest_path_detected(self):
        snap = create_snapshot(self.work, self.store)
        mpath = snap / "manifest.json"
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
        bad = dict(manifest["files"][0])
        bad["sha256"] = "0" * 64
        manifest["files"] = [bad, *manifest["files"]]
        mpath.chmod(0o644)
        mpath.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
        errors = verify_snapshot(snap)
        self.assertTrue(any("duplicate manifest path" in e for e in errors), errors)

    def test_extra_payload_file_detected(self):
        snap = create_snapshot(self.work, self.store)
        (snap / "payload" / "smuggled.txt").write_bytes(b"x\n")
        self.assertTrue(any("unexpected" in e for e in verify_snapshot(snap)))

    def test_missing_payload_file_detected(self):
        snap = create_snapshot(self.work, self.store)
        payload = snap / "payload" / "sub" / "b.txt"
        payload.chmod(0o644)
        payload.unlink()
        self.assertTrue(any("missing payload" in e for e in verify_snapshot(snap)))

    def test_restore_refuses_dest_inside_snapshot(self):
        snap = create_snapshot(self.work, self.store)
        with self.assertRaises(ValueError):
            restore_snapshot(snap, snap / "payload")

    def test_restore_refuses_snapshot_inside_dest(self):
        snap = create_snapshot(self.work, self.store)
        with self.assertRaises(ValueError):
            restore_snapshot(snap, self.base)

    def test_git_dir_excluded(self):
        gitfile = self.work / ".git" / "config"
        gitfile.parent.mkdir(parents=True, exist_ok=True)
        gitfile.write_bytes(b"[core]\n")
        snap = create_snapshot(self.work, self.store)
        manifest = json.loads((snap / "manifest.json").read_text(encoding="utf-8"))
        self.assertNotIn(".git/config", {f["path"] for f in manifest["files"]})

    def test_empty_tree_snapshot(self):
        empty = self.base / "empty"
        empty.mkdir()
        snap = create_snapshot(empty, self.store)
        self.assertEqual(verify_snapshot(snap), [])
        dest = self.base / "dest"
        (dest / "junk.txt").parent.mkdir(parents=True)
        (dest / "junk.txt").write_bytes(b"x\n")
        restore_snapshot(snap, dest)
        self.assertEqual(list(dest.rglob("*")), [])

    def test_cli_round_trip_and_tamper_exit_code(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(snap_mod.main(
                ["create", "--src", str(self.work), "--snapshots", str(self.store)]), 0)
            snap = next(self.store.iterdir())
            self.assertEqual(snap_mod.main(["verify", "--snapshot", str(snap)]), 0)
            self.assertEqual(snap_mod.main(
                ["restore", "--snapshot", str(snap), "--dest", str(self.work)]), 0)
            payload = snap / "payload" / "a.txt"
            payload.chmod(0o644)
            payload.write_bytes(b"evil\n")
            self.assertEqual(snap_mod.main(["verify", "--snapshot", str(snap)]), 1)

    def test_malformed_manifest_detected_not_crash(self):
        snap = create_snapshot(self.work, self.store)
        mpath = snap / "manifest.json"
        mpath.chmod(0o644)
        mpath.write_text(json.dumps({"id": "x", "files": ["oops"]}), encoding="utf-8")
        self.assertTrue(verify_snapshot(snap))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(snap_mod.main(["verify", "--snapshot", str(snap)]), 1)

    def test_rollback_drill_passes(self):
        ok, lines = run_drill(self.base / "drill")
        self.assertTrue(ok, lines)
        self.assertTrue(any("byte-identical" in line for line in lines))
        self.assertTrue(any("ledger" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
