import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "steward"))
from dispatch_dryrun import (  # noqa: E402
    STATUS_CAP_EXCEEDED,
    STATUS_MALFORMED,
    STATUS_PASSED,
    STATUS_ROLLED_BACK,
    STATUS_SNAPSHOT_MISSING,
    STATUS_TIMEOUT,
    DispatchPacket,
    generate_export_checklist,
    rollback,
    run_demo,
    run_dispatch,
    seal_and_verify,
)
from ledger import append_entry, verify_path  # noqa: E402


def make_packet(cap=3):
    return DispatchPacket(
        packet_id="packet-test-1", stage="s1", seat="builder", cap=cap,
        acceptance_command="generic check", acceptance_expect_exit=0,
    )


def ok_return(packet, packet_hash, attempt=1, **over):
    raw = {
        "packet_id": packet.packet_id,
        "packet_hash": packet_hash,
        "seat": packet.seat,
        "stage": packet.stage,
        "outcome": "ok",
        "summary": "generic increment applied",
        "observed_exit": packet.acceptance_expect_exit,
        "commands_run": [
            {"command": packet.acceptance_command, "exit": packet.acceptance_expect_exit, "result": "observed once"}
        ],
        "files": {"increment.txt": "generic increment content\n"},
    }
    raw.update(over)
    return raw


class TestDispatchDryRun(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.base = Path(self.dir.name) / "run"

    def tearDown(self):
        self.dir.cleanup()

    def test_happy_path_passes_and_seals(self):
        packet = make_packet()
        run = run_dispatch(self.base, packet, lambda p, h, a: ok_return(p, h))
        self.assertEqual(run.status, STATUS_PASSED)
        self.assertEqual(run.attempts_used, 1)
        events = [e["event"] for e in run.ledger_entries()]
        self.assertEqual(events, ["snapshot", "increment", "snapshot", "verdict"])
        self.assertTrue((run.work / "increment.txt").exists())
        ok, _ = seal_and_verify(run)
        self.assertTrue(ok)
        path, text = generate_export_checklist(run)
        self.assertTrue(path.exists())
        self.assertIn(f"count {run.checkpoint_count}", text)
        self.assertIn(run.checkpoint_head, text)
        self.assertIn("NOT RUN", text)

    def test_retry_within_cap_then_pass(self):
        packet = make_packet(cap=3)
        calls = []

        def seat(p, h, attempt):
            calls.append(attempt)
            if attempt < 3:
                return ok_return(p, h, outcome="fail", observed_exit=1)
            return ok_return(p, h)

        run = run_dispatch(self.base, packet, seat)
        self.assertEqual(run.status, STATUS_PASSED)
        self.assertEqual(calls, [1, 2, 3])
        self.assertEqual(run.attempts_used, 3)

    def test_cap_exceeded_after_exact_attempts(self):
        packet = make_packet(cap=2)
        calls = []

        def seat(p, h, attempt):
            calls.append(attempt)
            return ok_return(p, h, outcome="fail", observed_exit=1)

        run = run_dispatch(self.base, packet, seat)
        self.assertEqual(run.status, STATUS_CAP_EXCEEDED)
        self.assertEqual(calls, [1, 2])
        events = [e["event"] for e in run.ledger_entries()]
        self.assertIn("finding", events)
        self.assertIn("escalation", events)
        self.assertNotIn("verdict", events)
        self.assertFalse((run.work / "increment.txt").exists())

    def test_wrong_acceptance_exit_consumes_cap(self):
        packet = make_packet(cap=1)
        run = run_dispatch(self.base, packet, lambda p, h, a: ok_return(p, h, observed_exit=7))
        self.assertEqual(run.status, STATUS_CAP_EXCEEDED)
        self.assertFalse((run.work / "increment.txt").exists())

    def test_packet_hash_mismatch_is_malformed(self):
        packet = make_packet()

        def seat(p, h, attempt):
            raw = ok_return(p, h)
            raw["packet_hash"] = "0" * 64
            return raw

        run = run_dispatch(self.base, packet, seat)
        self.assertEqual(run.status, STATUS_MALFORMED)
        self.assertIn("packet hash", run.detail)
        self.assertFalse((run.work / "increment.txt").exists())
        self.assertEqual([e["event"] for e in run.ledger_entries()], ["snapshot", "escalation"])

    def test_malformed_missing_and_extra_fields(self):
        packet = make_packet()

        def missing_seat(p, h, attempt):
            raw = ok_return(p, h)
            del raw["summary"]
            return raw

        run = run_dispatch(self.base, packet, missing_seat)
        self.assertEqual(run.status, STATUS_MALFORMED)
        self.assertIn("missing field 'summary'", run.detail)
        base2 = Path(self.dir.name) / "run2"

        def extra_seat(p, h, attempt):
            return {**ok_return(p, h), "unexpected": "value"}

        run2 = run_dispatch(base2, packet, extra_seat)
        self.assertEqual(run2.status, STATUS_MALFORMED)
        self.assertIn("unexpected field", run2.detail)

    def test_path_escape_is_malformed(self):
        packet = make_packet()
        run = run_dispatch(
            self.base, packet,
            lambda p, h, a: ok_return(p, h, files={"../escape.txt": "outside\n"}),
        )
        self.assertEqual(run.status, STATUS_MALFORMED)
        self.assertFalse((self.base / "escape.txt").exists())
        self.assertFalse((run.work / "increment.txt").exists())

    def test_seat_raise_is_malformed(self):
        def seat(p, h, attempt):
            raise RuntimeError("scripted crash")

        run = run_dispatch(self.base, make_packet(), seat)
        self.assertEqual(run.status, STATUS_MALFORMED)
        self.assertIn("RuntimeError", run.detail)

    def test_seat_timeout_escalates_without_increment(self):
        def seat(p, h, attempt):
            time.sleep(0.5)
            return ok_return(p, h)

        run = run_dispatch(self.base, make_packet(), seat, timeout_s=0.05)
        self.assertEqual(run.status, STATUS_TIMEOUT)
        self.assertFalse((run.work / "increment.txt").exists())
        events = [e["event"] for e in run.ledger_entries()]
        self.assertEqual(events, ["snapshot", "escalation"])

    def test_ledger_tamper_detected_and_seal_fails(self):
        packet = make_packet()
        run = run_dispatch(self.base, packet, lambda p, h, a: ok_return(p, h))
        lines = run.ledger.read_text(encoding="utf-8").splitlines()
        entry = json.loads(lines[0])
        entry["summary"] = "altered after the fact"
        lines[0] = json.dumps(entry, sort_keys=True)
        run.ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")
        _, errors = verify_path(run.ledger)
        self.assertTrue(errors)
        ok, _ = seal_and_verify(run)
        self.assertFalse(ok)
        with self.assertRaises(ValueError):
            append_entry(run.ledger, "builder", "s1", "increment", "more", ts="2026-01-01T00:09:00+00:00")

    def test_truncation_detected_only_with_anchor(self):
        packet = make_packet()
        run = run_dispatch(self.base, packet, lambda p, h, a: ok_return(p, h))
        ok, _ = seal_and_verify(run)
        self.assertTrue(ok)
        lines = run.ledger.read_text(encoding="utf-8").splitlines()
        run.ledger.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
        _, bare = verify_path(run.ledger)
        self.assertEqual(bare, [])
        _, anchored = verify_path(
            run.ledger, expected_count=run.checkpoint_count, expected_head=run.checkpoint_head
        )
        self.assertTrue(any("possible truncation" in e for e in anchored))

    def test_rollback_restores_intake_byte_identical(self):
        packet = make_packet()
        run = run_dispatch(self.base, packet, lambda p, h, a: ok_return(p, h))
        self.assertEqual(run.status, STATUS_PASSED)
        (run.work / "increment.txt").write_text("mutated\n", encoding="utf-8")
        (run.work / "seed.txt").unlink()
        (run.work / "extra.txt").write_text("extra\n", encoding="utf-8")
        status = rollback(run, run.intake_snapshot)
        self.assertEqual(status, STATUS_ROLLED_BACK)
        self.assertEqual((run.work / "seed.txt").read_text(encoding="utf-8"), "frozen intake\n")
        self.assertFalse((run.work / "increment.txt").exists())
        self.assertFalse((run.work / "extra.txt").exists())
        _, errors = verify_path(run.ledger)
        self.assertEqual(errors, [])
        self.assertIn("rollback", [e["event"] for e in run.ledger_entries()])

    def test_snapshot_missing_refuses_and_escalates(self):
        packet = make_packet()
        run = run_dispatch(self.base, packet, lambda p, h, a: ok_return(p, h))
        before = (run.work / "increment.txt").read_bytes()
        status = rollback(run, "0" * 64)
        self.assertEqual(status, STATUS_SNAPSHOT_MISSING)
        self.assertEqual((run.work / "increment.txt").read_bytes(), before)
        self.assertIn("escalation", [e["event"] for e in run.ledger_entries()])
        _, errors = verify_path(run.ledger)
        self.assertEqual(errors, [])

    def test_tampered_snapshot_refused(self):
        packet = make_packet()
        run = run_dispatch(self.base, packet, lambda p, h, a: ok_return(p, h))
        payload = run.snapshots_dir / run.increment_snapshot / "payload" / "increment.txt"
        payload.chmod(0o644)
        payload.write_text("tampered payload\n", encoding="utf-8")
        before = (run.work / "increment.txt").read_bytes()
        status = rollback(run, run.increment_snapshot)
        self.assertEqual(status, STATUS_SNAPSHOT_MISSING)
        self.assertIn("does not verify", run.detail)
        self.assertEqual((run.work / "increment.txt").read_bytes(), before)

    def test_invalid_packet_rejected(self):
        with self.assertRaises(ValueError):
            run_dispatch(self.base, make_packet(cap=0), lambda p, h, a: ok_return(p, h))
        bad_seat = DispatchPacket(
            packet_id="packet-test-2", stage="s1", seat="bogus", cap=1,
            acceptance_command="generic check",
        )
        with self.assertRaises(ValueError):
            run_dispatch(Path(self.dir.name) / "run-bad", bad_seat, lambda p, h, a: {})

    def test_checklist_states_not_run_honestly(self):
        packet = make_packet()
        run = run_dispatch(self.base, packet, lambda p, h, a: ok_return(p, h))
        seal_and_verify(run)
        _, text = generate_export_checklist(run)
        self.assertIn("NOT RUN (no rollback in this dry run)", text)
        self.assertIn("NOT RUN (dry run writes evidence in a temp dir only)", text)
        self.assertIn("Ledger anchored verify (pre-export checkpoint) | PASS", text)

    def test_demo_flow_passes(self):
        ok, lines, run = run_demo()
        self.assertTrue(ok)
        self.assertTrue(any(line == "DRYRUN PASS" for line in lines))
        self.assertFalse((run.work / "increment.txt").exists())


if __name__ == "__main__":
    unittest.main()
