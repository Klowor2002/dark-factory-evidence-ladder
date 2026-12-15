#!/usr/bin/env bash
# Deterministic steward gate: mandate lint + unit tests + ledger round-trip
# + snapshot/rollback drill + local no-network smoke probe. Stdlib only.
# Docker mode is additive: --docker-image IMG --docker-cmd CMD (see smoke help).
set -eu
cd "$(dirname "$0")/.."

echo "== mandate lint =="
python3 steward/mandate_lint.py mandates

echo "== unit tests =="
python3 -m unittest discover -s tests -v

echo "== ledger round-trip =="
TMPLEDGER="$(mktemp)"
trap 'rm -f "$TMPLEDGER"' EXIT
python3 steward/ledger.py append --ledger "$TMPLEDGER" --seat steward --stage gate --event gate --summary "gate ledger round-trip" --ts "2026-01-01T00:00:00+00:00"
python3 steward/ledger.py verify --ledger "$TMPLEDGER" --expect-count 1

echo "== snapshot/rollback drill =="
python3 steward/rollback_drill.py

echo "== dispatch dry-run =="
python3 steward/dispatch_dryrun.py

echo "== smoke probe (demo service, loopback) =="
PORT="${SMOKE_PORT:-18099}"
python3 examples/demo_service.py --port "$PORT" &
SVC_PID=$!
trap 'kill $SVC_PID 2>/dev/null || true; rm -f "$TMPLEDGER"' EXIT
sleep 1
python3 steward/smoke_no_network.py --target-url "http://127.0.0.1:$PORT/healthz"

echo "GATE PASS"
