import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "steward"))
from ledger import GENESIS_PREV, append_entry, entry_hash, main, verify_path  # noqa: E402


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

    def _rewrite(self, lines):
        Path(self.path).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_reorder_detected(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        self._rewrite([lines[0], lines[2], lines[1]])
        _, errors = verify_path(self.path)
        self.assertTrue(errors)
        self.assertTrue(any("seq" in x for x in errors))

    def test_truncate_last_detected_with_anchor(self):
        self._append3()
        entries, _ = verify_path(self.path)
        head = entries[-1]["hash"]
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        self._rewrite(lines[:2])
        # Documented limitation: a bare prefix is a valid chain...
        _, bare = verify_path(self.path)
        self.assertEqual(bare, [])
        # ...so truncation must be anchored on count and/or head.
        _, by_count = verify_path(self.path, expected_count=3)
        self.assertTrue(any("possible truncation" in x for x in by_count))
        _, by_head = verify_path(self.path, expected_head=head)
        self.assertTrue(any("possible truncation" in x for x in by_head))
        _, anchored_ok = verify_path(self.path, expected_count=2, expected_head=json.loads(lines[1])["hash"])
        self.assertEqual(anchored_ok, [])

    def test_truncate_middle_detected(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        self._rewrite([lines[0], lines[2]])
        _, errors = verify_path(self.path)
        self.assertTrue(errors)

    def test_drop_genesis_detected(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        self._rewrite(lines[1:])
        _, errors = verify_path(self.path)
        self.assertTrue(errors)

    def test_extra_field_injection_detected(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        e = json.loads(lines[0])
        e["approved"] = True
        lines[0] = json.dumps(e, sort_keys=True)
        self._rewrite(lines)
        _, errors = verify_path(self.path)
        self.assertTrue(any("unexpected field" in x for x in errors))

    def test_hash_field_tamper_detected(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        e = json.loads(lines[0])
        e["hash"] = "f" * 64
        lines[0] = json.dumps(e, sort_keys=True)
        self._rewrite(lines)
        _, errors = verify_path(self.path)
        self.assertTrue(any("hash does not recompute" in x for x in errors))

    def test_bool_seq_detected(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        e = json.loads(lines[0])
        e["seq"] = True
        body = {k: e[k] for k in ("seq", "ts", "seat", "stage", "event", "summary", "prev_hash")}
        e["hash"] = entry_hash(body)
        lines[0] = json.dumps(e, sort_keys=True)
        self._rewrite(lines)
        _, errors = verify_path(self.path)
        self.assertTrue(any("seq" in x for x in errors))

    def test_missing_ledger_verify_fails(self):
        missing = str(Path(self.dir.name) / "nope.jsonl")
        with self.assertRaises(FileNotFoundError):
            verify_path(missing)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["verify", "--ledger", missing]), 1)

    def test_cli_anchor_flags_truncation(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        self._rewrite(lines[:2])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["verify", "--ledger", self.path, "--expect-count", "3"]), 1)
            self.assertEqual(main(["verify", "--ledger", self.path, "--expect-count", "2"]), 0)

    def test_non_object_line_detected_not_crash(self):
        Path(self.path).write_text("123\n", encoding="utf-8")
        _, errors = verify_path(self.path)
        self.assertTrue(any("not a JSON object" in x for x in errors))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["verify", "--ledger", self.path]), 1)

    def test_unknown_seat_or_event_detected_even_with_recomputed_hash(self):
        self._append3()
        lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        e = json.loads(lines[1])
        e["event"] = "smoke"
        body = {k: e[k] for k in ("seq", "ts", "seat", "stage", "event", "summary", "prev_hash")}
        e["hash"] = entry_hash(body)
        lines[1] = json.dumps(e, sort_keys=True)
        # Re-chain entry 3 onto the recomputed hash so only the event is wrong.
        e3 = json.loads(lines[2])
        e3["prev_hash"] = e["hash"]
        body3 = {k: e3[k] for k in ("seq", "ts", "seat", "stage", "event", "summary", "prev_hash")}
        e3["hash"] = entry_hash(body3)
        lines[2] = json.dumps(e3, sort_keys=True)
        Path(self.path).write_text("\n".join(lines) + "\n", encoding="utf-8")
        _, errors = verify_path(self.path)
        self.assertTrue(any("not in allowed events" in x for x in errors), errors)
        with self.assertRaises(ValueError):
            append_entry(self.path, "bogus-seat", "s2", "increment", "more",
                         ts="2026-01-01T00:03:00+00:00")
        with self.assertRaises(ValueError):
            append_entry(self.path, "builder", "s2", "smoke", "more",
                         ts="2026-01-01T00:03:00+00:00")

    def test_append_without_trailing_newline(self):
        self._append3()
        text = Path(self.path).read_text(encoding="utf-8").rstrip("\n")
        Path(self.path).write_text(text, encoding="utf-8")
        append_entry(self.path, "builder", "s2", "increment", "fourth", ts="2026-01-01T00:03:00+00:00")
        entries, errors = verify_path(self.path)
        self.assertEqual(errors, [])
        self.assertEqual(len(entries), 4)


if __name__ == "__main__":
    unittest.main()
