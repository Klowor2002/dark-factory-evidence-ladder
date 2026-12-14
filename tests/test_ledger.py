import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "steward"))
from ledger import GENESIS_PREV, append_entry, entry_hash, verify_path  # noqa: E402


class TestLedger(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = str(Path(self.dir.name) / "ledger.jsonl")

    def tearDown(self):
        self.dir.cleanup()

    def _append3(self):
        append_entry(self.path, "planner", "s0", "intake", "brief frozen", ts="2026-01-01T00:00:00+00:00")
        append_entry(self.path, "builder", "s1", "increment", "slice built", ts="2026-01-01T00:01:00+00:00")
        append_entry(self.path, "steward", "s1", "verdict", "stage passed", ts="2026-01-01T00:02:00+00:00")

    def test_append_and_verify(self):
        self._append3()
        entries, errors = verify_path(self.path)
        self.assertEqual(errors, [])
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0]["prev_hash"], GENESIS_PREV)
        self.assertEqual(entries[1]["prev_hash"], entries[0]["hash"])
        self.assertEqual([e["seq"] for e in entries], [1, 2, 3])

    def test_hash_recomputes(self):
        self._append3()
        entries, _ = verify_path(self.path)
        for e in entries:
            body = {k: e[k] for k in ("seq", "ts", "seat", "stage", "event", "summary", "prev_hash")}
            self.assertEqual(e["hash"], entry_hash(body))

    def test_empty_ledger_verifies_zero(self):
        Path(self.path).write_text("", encoding="utf-8")
        entries, errors = verify_path(self.path)
        self.assertEqual((len(entries), errors), (0, []))

    def test_tampered_summary_detected(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        e = json.loads(lines[0])
        e["summary"] = "altered"
        lines[0] = json.dumps(e, sort_keys=True)
        Path(self.path).write_text("\n".join(lines) + "\n", encoding="utf-8")
        _, errors = verify_path(self.path)
        self.assertTrue(any("hash does not recompute" in x for x in errors))

    def test_broken_prev_link_detected(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        e = json.loads(lines[1])
        e["prev_hash"] = GENESIS_PREV
        lines[1] = json.dumps(e, sort_keys=True)
        Path(self.path).write_text("\n".join(lines) + "\n", encoding="utf-8")
        _, errors = verify_path(self.path)
        joined = " ".join(errors)
        self.assertTrue("prev_hash mismatch" in joined or "hash does not recompute" in joined)

    def test_seq_gap_detected(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        e = json.loads(lines[2])
        e["seq"] = 9
        lines[2] = json.dumps(e, sort_keys=True)
        Path(self.path).write_text("\n".join(lines) + "\n", encoding="utf-8")
        _, errors = verify_path(self.path)
        self.assertTrue(any("seq" in x for x in errors))

    def test_refuses_append_to_tampered_ledger(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        e = json.loads(lines[0])
        e["summary"] = "altered"
        lines[0] = json.dumps(e, sort_keys=True)
        Path(self.path).write_text("\n".join(lines) + "\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            append_entry(self.path, "builder", "s2", "increment", "more", ts="2026-01-01T00:03:00+00:00")

    def test_invalid_json_line_detected(self):
        Path(self.path).write_text("{not json}\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            verify_path(self.path)


if __name__ == "__main__":
    unittest.main()
