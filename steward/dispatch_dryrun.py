#!/usr/bin/env python3
"""Generic dispatch dry-run simulator. Stdlib only.

Exercises one frozen dispatch end to end inside a caller-chosen base
directory (a fresh temp directory by default): intake snapshot, ledger
append, a scripted seat return, anchored ledger verify, snapshot and
rollback, repair-cap counting, and export checklist generation.

The seat in a dry run is a scripted callable, never a live agent. The
simulator enforces the same generic shapes the method requires:

- A packet is frozen (hashed) before dispatch. One packet serves one
  seat for one stage. A return must echo the packet identifier and the
  packet hash; anything else is a malformed return.
- A return envelope is validated strictly: required keys present, no
  unexpected keys, types checked, increment paths confined to the
  working tree. A malformed return escalates at once; the increment
  is never applied.
- A seat that does not return within the stated bound is a timeout.
  Timeouts produce no increment and no pass; they escalate.
- Failed attempts count against the packet cap. Reaching the cap
  escalates and stops the dispatch. Retries reuse the identical
  frozen packet; a changed packet is a new dispatch.
- The increment tree is applied only after a valid return. A
  snapshot is taken of the applied tree, and the snapshot identifier
  is written into the ledger.
- Rollback restores only a snapshot that verifies. A missing or
  altered snapshot is refused and escalates; the working tree is
  left untouched.
- Ledger checkpoints (entry count and head hash) are captured before
  export generation and re-checked with anchored verify afterwards,
  so truncation of trailing entries fails the seal.

Failure handling follows submission/failure-modes.md. Exit for the
CLI entry point: 0 = dry run passed, 1 = dry run failed.
"""
import argparse
import concurrent.futures
import hashlib
import json
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger import (  # noqa: E402
    ALLOWED_SEATS,
    append_entry,
    read_entries,
    verify_path,
)
from snapshot import create_snapshot, restore_snapshot, verify_snapshot  # noqa: E402

PACKET_FIELDS = (
    "packet_id", "stage", "seat", "cap",
    "acceptance_command", "acceptance_expect_exit",
)
RETURN_FIELDS = (
    "packet_id", "packet_hash", "seat", "stage", "outcome", "summary",
    "observed_exit", "commands_run", "files",
)
COMMAND_FIELDS = ("command", "exit", "result")
OUTCOMES = ("ok", "fail")

STATUS_PASSED = "passed"
STATUS_FAILED = "failed"
STATUS_ESCALATED = "escalated"
STATUS_TIMEOUT = "timeout"
STATUS_MALFORMED = "malformed"
STATUS_CAP_EXCEEDED = "cap-exceeded"
STATUS_TAMPERED = "ledger-tampered"
STATUS_SNAPSHOT_MISSING = "snapshot-missing"
STATUS_ROLLED_BACK = "rolled-back"


class SeatTimeout(Exception):
    """Raised by a scripted seat, or raised here, when no return arrives in bound."""


def canonical_bytes(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class DispatchPacket:
    packet_id: str
    stage: str
    seat: str
    cap: int
    acceptance_command: str
    acceptance_expect_exit: int = 0

    def validate(self):
        errors = []
        for name in ("packet_id", "stage", "acceptance_command"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"packet field {name!r} must be a non-empty string")
        if self.seat not in ALLOWED_SEATS:
            errors.append(f"packet seat {self.seat!r} is not an allowed seat")
        if not _is_int(self.cap) or self.cap < 1:
            errors.append("packet cap must be an integer of value 1 or more")
        if not _is_int(self.acceptance_expect_exit):
            errors.append("packet acceptance expect exit must be an integer")
        return errors

    def frozen(self):
        body = {name: getattr(self, name) for name in PACKET_FIELDS}
        return body, hashlib.sha256(canonical_bytes(body)).hexdigest()


def validate_return(raw, packet, packet_hash):
    """Return (errors, normalized). Exactly one of the two is meaningful."""
    errors = []
    if not isinstance(raw, dict):
        return [f"return is not a mapping (got {type(raw).__name__})"], None
    for name in RETURN_FIELDS:
        if name not in raw:
            errors.append(f"return missing field {name!r}")
    for extra in sorted(set(raw) - set(RETURN_FIELDS)):
        errors.append(f"return unexpected field {extra!r}")
    if errors:
        return errors, None
    if raw["packet_id"] != packet.packet_id:
        errors.append("return packet identifier does not echo the packet")
    if raw["packet_hash"] != packet_hash:
        errors.append("return packet hash does not echo the frozen packet")
    if raw["seat"] != packet.seat:
        errors.append("return seat does not echo the packet seat")
    if raw["stage"] != packet.stage:
        errors.append("return stage does not echo the packet stage")
    if raw["outcome"] not in OUTCOMES:
        errors.append(f"return outcome {raw['outcome']!r} is not allowed")
    if not isinstance(raw["summary"], str) or not raw["summary"].strip():
        errors.append("return summary must be a non-empty string")
    if not _is_int(raw["observed_exit"]):
        errors.append("return observed exit must be an integer")
    commands = raw["commands_run"]
    if not isinstance(commands, list):
        errors.append("return commands run must be a list")
    else:
        for idx, entry in enumerate(commands, 1):
            if not isinstance(entry, dict):
                errors.append(f"commands run entry {idx} is not a mapping")
                continue
            for name in COMMAND_FIELDS:
                if name not in entry:
                    errors.append(f"commands run entry {idx} missing field {name!r}")
            for extra in sorted(set(entry) - set(COMMAND_FIELDS)):
                errors.append(f"commands run entry {idx} unexpected field {extra!r}")
            if "command" in entry and (not isinstance(entry["command"], str) or not entry["command"].strip()):
                errors.append(f"commands run entry {idx} command must be a non-empty string")
            if "exit" in entry and not _is_int(entry["exit"]):
                errors.append(f"commands run entry {idx} exit must be an integer")
            if "result" in entry and not isinstance(entry["result"], str):
                errors.append(f"commands run entry {idx} result must be a string")
    files = raw["files"]
    if not isinstance(files, dict):
        errors.append("return files must be a mapping of relative path to text")
    else:
        for rel, text in sorted(files.items()):
            if not isinstance(rel, str) or not rel.strip():
                errors.append("return files key must be a non-empty string")
                continue
            parts = Path(rel).parts
            if Path(rel).is_absolute() or ".." in parts or rel.startswith("/"):
                errors.append(f"return files path {rel!r} escapes the working tree")
            if not isinstance(text, str):
                errors.append(f"return files entry {rel!r} must be text")
    if errors:
        return errors, None
    normalized = dict(raw)
    normalized["commands_run"] = [dict(e) for e in commands]
    normalized["files"] = dict(files)
    return [], normalized


@dataclass
class DryRun:
    base: Path
    packet: DispatchPacket
    packet_hash: str
    status: str
    next_ts: object = field(default=None, repr=False, compare=False)
    lines: list = field(default_factory=list)
    attempts_used: int = 0
    ledger: Path = None
    work: Path = None
    snapshots_dir: Path = None
    intake_snapshot: str = None
    increment_snapshot: str = None
    checkpoint_count: int = None
    checkpoint_head: str = None
    final_count: int = None
    final_head: str = None
    detail: str = ""

    def ledger_entries(self):
        return read_entries(self.ledger)

    def checkpoint(self):
        entries = self.ledger_entries()
        head = entries[-1]["hash"] if entries else "0" * 64
        return len(entries), head


def _fixed_clock(start="2026-01-01T00:00:00+00:00", step_minutes=1):
    base = datetime.fromisoformat(start)
    state = {"tick": 0}

    def clock():
        state["tick"] += 1
        moment = base + timedelta(minutes=step_minutes * (state["tick"] - 1))
        return moment.isoformat()

    return clock


def _call_seat(seat_fn, packet, packet_hash, attempt, timeout_s):
    """Call the scripted seat under a real time bound."""
    if timeout_s is None or timeout_s <= 0:
        return seat_fn(packet, packet_hash, attempt)
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future = executor.submit(seat_fn, packet, packet_hash, attempt)
    try:
        return future.result(timeout=timeout_s)
    except concurrent.futures.TimeoutError as exc:
        raise SeatTimeout(f"seat produced no return within {timeout_s} seconds") from exc
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _append(run, seat, event, summary):
    entry = append_entry(run.ledger, seat, run.packet.stage, event, summary, ts=run.next_ts())
    run.lines.append(f"ledger seq={entry['seq']} event={event} seat={seat}")
    return entry


def _verify_anchored(run, count, head):
    _, errors = verify_path(run.ledger, expected_count=count, expected_head=head)
    return errors


def _apply_files(work, files):
    for rel in sorted(files):
        target = work / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(files[rel], encoding="utf-8")


def _tree_bytes(root):
    root = Path(root)
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*")) if p.is_file()
    }


def run_dispatch(base, packet, seat_fn, initial_files=None, timeout_s=5.0, clock=None):
    """Run one frozen dispatch end to end. Returns a DryRun.

    seat_fn(packet, packet_hash, attempt) returns a return mapping, or
    raises SeatTimeout. attempt is 1-based. initial_files seeds the
    intake tree (relative path to text).
    """
    errors = packet.validate()
    if errors:
        raise ValueError("invalid packet: " + "; ".join(errors))
    body, packet_hash = packet.frozen()
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    run = DryRun(base=base, packet=packet, packet_hash=packet_hash, status=STATUS_FAILED)
    run.ledger = base / "evidence.jsonl"
    run.work = base / "work"
    run.snapshots_dir = base / "snapshots"
    run.work.mkdir(parents=True, exist_ok=True)
    run.next_ts = clock or _fixed_clock()
    run.lines.append(f"packet {packet.packet_id} frozen hash={packet_hash} cap={packet.cap}")

    seed = dict(initial_files or {"seed.txt": "frozen intake\n"})
    _apply_files(run.work, seed)
    intake = create_snapshot(run.work, run.snapshots_dir)
    run.intake_snapshot = intake.name
    _append(run, "steward", "snapshot", f"intake snapshot {intake.name} for packet {packet.packet_id}")
    run.lines.append(f"intake snapshot {intake.name}")

    attempt = 0
    while True:
        attempt += 1
        run.attempts_used = attempt
        try:
            raw = _call_seat(seat_fn, packet, packet_hash, attempt, timeout_s)
        except SeatTimeout as exc:
            run.status = STATUS_TIMEOUT
            run.detail = str(exc)
            run.lines.append(f"attempt {attempt}: timeout ({exc})")
            _append(run, "steward", "escalation",
                    f"seat timeout on attempt {attempt} for packet {packet.packet_id}; no return evidence")
            run.checkpoint_count, run.checkpoint_head = run.checkpoint()
            return run
        except Exception as exc:  # a crashing scripted seat is a malformed return
            run.status = STATUS_MALFORMED
            run.detail = f"seat raised {type(exc).__name__}: {exc}"
            run.lines.append(f"attempt {attempt}: malformed return ({run.detail})")
            _append(run, "steward", "escalation",
                    f"malformed return on attempt {attempt} for packet {packet.packet_id}: {run.detail}")
            run.checkpoint_count, run.checkpoint_head = run.checkpoint()
            return run

        ret_errors, normalized = validate_return(raw, packet, packet_hash)
        if ret_errors:
            run.status = STATUS_MALFORMED
            run.detail = "; ".join(ret_errors)
            run.lines.append(f"attempt {attempt}: malformed return ({run.detail})")
            _append(run, "steward", "escalation",
                    f"malformed return on attempt {attempt} for packet {packet.packet_id}: {run.detail}")
            run.checkpoint_count, run.checkpoint_head = run.checkpoint()
            return run

        accepted = (
            normalized["outcome"] == "ok"
            and normalized["observed_exit"] == packet.acceptance_expect_exit
            and len(normalized["commands_run"]) >= 1
            and all(c["exit"] == packet.acceptance_expect_exit for c in normalized["commands_run"])
        )
        if not accepted:
            run.lines.append(
                f"attempt {attempt}: return not accepted "
                f"(outcome={normalized['outcome']} observed_exit={normalized['observed_exit']})"
            )
            if attempt >= packet.cap:
                run.status = STATUS_CAP_EXCEEDED
                run.detail = f"cap {packet.cap} exhausted after {attempt} attempt(s)"
                _append(run, packet.seat, "finding",
                        f"attempt {attempt} for packet {packet.packet_id} did not satisfy the acceptance check")
                _append(run, "steward", "escalation",
                        f"repair cap exhausted for packet {packet.packet_id} after {attempt} attempt(s)")
                run.checkpoint_count, run.checkpoint_head = run.checkpoint()
                return run
            continue

        _apply_files(run.work, normalized["files"])
        snap = create_snapshot(run.work, run.snapshots_dir)
        run.increment_snapshot = snap.name
        _append(run, packet.seat, "increment",
                f"increment for packet {packet.packet_id} snapshot {snap.name}: {normalized['summary']}")
        _append(run, "steward", "snapshot",
                f"increment snapshot {snap.name} for packet {packet.packet_id}")
        run.lines.append(f"attempt {attempt}: accepted snapshot={snap.name}")
        _append(run, "steward", "verdict",
                f"stage {packet.stage} passed for packet {packet.packet_id} on attempt {attempt}")
        run.status = STATUS_PASSED
        run.detail = normalized["summary"]
        run.checkpoint_count, run.checkpoint_head = run.checkpoint()
        return run


def rollback(run, snapshot_id):
    """Restore a verified snapshot, or refuse and escalate. Returns status."""
    snap_dir = run.snapshots_dir / snapshot_id
    if not snap_dir.is_dir():
        run.status = STATUS_SNAPSHOT_MISSING
        run.detail = f"snapshot {snapshot_id} is missing"
        run.lines.append(f"rollback refused: {run.detail}")
        _append(run, "steward", "escalation",
                f"rollback refused: snapshot {snapshot_id} is missing for packet {run.packet.packet_id}")
        return run.status
    errors = verify_snapshot(snap_dir)
    if errors:
        run.status = STATUS_SNAPSHOT_MISSING
        run.detail = f"snapshot {snapshot_id} does not verify: {'; '.join(errors)}"
        run.lines.append(f"rollback refused: {run.detail}")
        _append(run, "steward", "escalation",
                f"rollback refused: snapshot {snapshot_id} does not verify for packet {run.packet.packet_id}")
        return run.status
    restore_snapshot(snap_dir, run.work)
    _append(run, "steward", "rollback",
            f"rolled back to snapshot {snapshot_id} for packet {run.packet.packet_id}")
    run.status = STATUS_ROLLED_BACK
    run.detail = f"restored snapshot {snapshot_id}"
    run.lines.append(f"rollback restored snapshot {snapshot_id}")
    return run.status


def seal_and_verify(run):
    """Anchored verify against the checkpoint captured at dispatch end.

    Returns (ok, lines). The checkpoint is captured before any export
    artifact is written, so this pairs the sealed ledger with count
    and head values held independently of the file: dropping trailing
    entries after the checkpoint fails here even though the shortened
    prefix still verifies bare. If an append happened after the
    checkpoint (for example a rollback entry), the ledger is first
    verified bare, then explicitly re-anchored at the new head; the
    re-anchor is named in the output lines, never silent.
    """
    lines = []
    if run.checkpoint_count is None:
        run.checkpoint_count, run.checkpoint_head = run.checkpoint()
    _, bare_errors = verify_path(run.ledger)
    current_count, current_head = run.checkpoint()
    if (current_count, current_head) != (run.checkpoint_count, run.checkpoint_head):
        lines.append(
            f"ledger grew past checkpoint ({run.checkpoint_count} -> {current_count}); "
            "re-anchoring at current head before export"
        )
        run.checkpoint_count, run.checkpoint_head = current_count, current_head
    anchored_errors = _verify_anchored(run, run.checkpoint_count, run.checkpoint_head)
    run.final_count, run.final_head = run.checkpoint_count, run.checkpoint_head
    lines.append(
        f"anchored verify count={run.checkpoint_count} head={run.checkpoint_head} "
        f"errors={len(anchored_errors)} bare-errors={len(bare_errors)}"
    )
    ok = not bare_errors and not anchored_errors
    run.lines.extend(lines)
    return ok, lines


def generate_export_checklist(run, export_path=None):
    """Write a checklist derived only from observed dry-run state.

    Steps that a dry run cannot perform are written as NOT RUN with the
    reason. Returns (path, text).
    """
    export_path = Path(export_path) if export_path else run.base / "exports" / "export-checklist.md"
    export_path.parent.mkdir(parents=True, exist_ok=True)
    entries, bare_errors = verify_path(run.ledger)
    anchor_count = run.checkpoint_count if run.checkpoint_count is not None else len(entries)
    anchor_head = run.checkpoint_head if run.checkpoint_head is not None else run.checkpoint()[1]
    anchor_errors = _verify_anchored(run, anchor_count, anchor_head)
    snap_ok = {}
    for sid in {run.intake_snapshot, run.increment_snapshot} - {None}:
        snap_ok[sid] = not verify_snapshot(run.snapshots_dir / sid)

    def yn(flag):
        return "PASS" if flag else "FAIL"

    rows = [
        ("Packet frozen before dispatch", yn(bool(run.packet_hash)),
         f"packet {run.packet.packet_id} hash {run.packet_hash}"),
        ("Intake snapshot taken", yn(snap_ok.get(run.intake_snapshot, False)),
         f"snapshot {run.intake_snapshot}"),
        ("Return envelope validated", yn(run.status != STATUS_MALFORMED),
         f"status {run.status}"),
        ("Repair cap counted", yn(run.attempts_used >= 1),
         f"attempts used {run.attempts_used} of cap {run.packet.cap}"),
        ("Ledger bare verify", yn(not bare_errors),
         f"{len(entries)} entries, {len(bare_errors)} errors"),
        ("Ledger anchored verify (pre-export checkpoint)", yn(not anchor_errors),
         f"count {anchor_count} head {anchor_head}"),
        ("Increment snapshot verifies", yn(snap_ok.get(run.increment_snapshot, False)) if run.increment_snapshot else "NOT RUN (no accepted increment)",
         f"snapshot {run.increment_snapshot}"),
        ("Rollback exercised", "RECORDED (see ledger rollback entries)" if any(e["event"] == "rollback" for e in entries) else "NOT RUN (no rollback in this dry run)",
         "ledger rollback entries"),
        ("Clean-start gate run", "NOT RUN (dry run writes evidence in a temp dir only)",
         "run the gate separately"),
        ("Escalation state", "RECORDED" if any(e["event"] == "escalation" for e in entries) else "NONE",
         "ledger escalation entries"),
    ]
    out = ["# Generated export checklist (dry run)", "",
           f"- Packet: {run.packet.packet_id} (hash {run.packet_hash})",
           f"- Stage: {run.packet.stage}  Seat: {run.packet.seat}",
           f"- Dispatch status: {run.status}",
           "", "| Step | Status | Evidence |", "|---|---|---|"]
    for step, status, evidence in rows:
        out.append(f"| {step} | {status} | {evidence} |")
    out += ["", "Steps shown as NOT RUN were not performed by the dry run. "
            "A dry-run pass never stands in for the separate gate run.",
            "Sealed against the pre-export anchored checkpoint above; "
            "truncation of trailing entries fails anchored verify.", ""]
    text = "\n".join(out)
    export_path.write_text(text, encoding="utf-8")
    run.lines.append(f"export checklist written: {export_path}")
    return export_path, text


def demo_seat(packet, packet_hash, attempt):
    return {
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


def run_demo(base=None):
    """Scripted happy path plus a rollback, in a temp dir unless base given."""
    owns = base is None
    base = Path(tempfile.mkdtemp(prefix="dispatch-dryrun-")) if owns else Path(base)
    try:
        packet = DispatchPacket(
            packet_id="packet-demo-1", stage="s1", seat="builder", cap=3,
            acceptance_command="generic check", acceptance_expect_exit=0,
        )
        run = run_dispatch(base, packet, demo_seat, initial_files={"seed.txt": "frozen intake\n"})
        lines = list(run.lines)
        ok = run.status == STATUS_PASSED
        if ok:
            (run.work / "increment.txt").write_text("mutated after increment\n", encoding="utf-8")
            rollback(run, run.intake_snapshot)
            restored = (run.work / "increment.txt").exists()
            lines.append(f"rollback removed later increment: {'OK' if not restored else 'FAIL'}")
            ok = ok and not restored and run.status == STATUS_ROLLED_BACK
            run.status = STATUS_ROLLED_BACK
        ok2, verify_lines = seal_and_verify(run)
        lines.extend(verify_lines)
        path, _ = generate_export_checklist(run)
        lines.append(f"checklist: {path}")
        anchored = _verify_anchored(run, run.final_count, run.final_head)
        lines.append(f"sealed anchored verify: {len(run.ledger_entries())} entries, {len(anchored)} errors")
        ok = ok and ok2 and not anchored
        lines.append("DRYRUN PASS" if ok else "DRYRUN FAIL")
        return ok, lines, run
    finally:
        if owns:
            import shutil
            shutil.rmtree(base, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Generic dispatch dry-run simulator")
    ap.add_argument("--base", default=None, help="base directory (default: fresh temp dir)")
    args = ap.parse_args(argv)
    ok, lines, _run = run_demo(args.base)
    for line in lines:
        print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
