#!/usr/bin/env python3
"""Clean-container no-network smoke harness. Stdlib only (docker via CLI).

Modes:
  --target-url URL          Probe a running service (expects HTTP 200).
  --expect-outbound-blocked Attempt a short outbound connect; PASS only
                            if it is blocked (proves isolation, not localhost).
  --docker-image IMG --docker-cmd CMD [--port N]
                            Run CMD in a fresh container with --network
                            none and probe it over the container loopback
                            via docker exec (port publishing cannot reach
                            a --network none container: it has no veth).
                            The image must provide python3 or wget for the
                            in-container probe. Exit 2 if the docker
                            daemon/image is unavailable (honest skip,
                            never a silent pass).
Exit: 0 pass, 1 fail, 2 unavailable/usage.
"""
import argparse
import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

OUTBOUND_PROBES = [("1.1.1.1", 80)]


def probe_target(url, timeout=5.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            body = r.read(4096)
            return r.status == 200, f"HTTP {r.status} {body[:200]!r}"
    except (urllib.error.URLError, OSError) as e:
        return False, f"probe failed: {e}"


def probe_outbound_blocked(timeout=3.0):
    for host, port in OUTBOUND_PROBES:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return False, f"outbound connect to {host}:{port} SUCCEEDED (not isolated)"
        except OSError as e:
            return True, f"outbound to {host}:{port} blocked: {e}"
    return True, "all outbound probes blocked"


def docker_available():
    try:
        r = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"],
                           capture_output=True, text=True, timeout=15)
        return r.returncode == 0 and bool(r.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        return False


def _exec_probe(name, port, health_path):
    py = ("import urllib.request,sys;"
          f"sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:{port}{health_path}',timeout=3).status==200 else 1)")
    r = subprocess.run(["docker", "exec", name, "python3", "-c", py],
                       capture_output=True, text=True, timeout=15)
    if r.returncode == 0:
        return True, "HTTP 200 via in-container loopback"
    r2 = subprocess.run(["docker", "exec", name, "wget", "-qO-", f"http://127.0.0.1:{port}{health_path}"],
                        capture_output=True, text=True, timeout=15)
    if r2.returncode == 0:
        return True, f"HTTP 200 via in-container loopback: {r2.stdout.strip()[:120]}"
    return False, (r.stderr.strip() or r2.stderr.strip() or "exec probe failed")[:200]


def _exec_outbound_blocked(name):
    py = ("import socket;socket.setdefaulttimeout(3);"
          "socket.create_connection(('1.1.1.1',80))")
    r = subprocess.run(["docker", "exec", name, "python3", "-c", py],
                       capture_output=True, text=True, timeout=15)
    if r.returncode == 0:
        return False, "outbound connect SUCCEEDED inside container"
    return True, f"outbound blocked inside container: {(r.stderr.strip().splitlines() or [''])[-1][:120]}"


def run_docker(image, cmd, port, health_path="/healthz", timeout=60, volumes=()):
    """Start cmd under --network none; returns (ok, detail). ok None = unavailable."""
    if not docker_available():
        return None, "docker daemon unavailable"
    name = f"steward-smoke-{int(time.time())}"
    argv = ["docker", "run", "-d", "--rm", "--network", "none", "--name", name]
    for v in volumes:
        argv += ["-v", v]
    argv += [image, "sh", "-c", cmd]
    run = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    if run.returncode != 0:
        return None, f"docker run failed (image present?): {run.stderr.strip()[:300]}"
    try:
        deadline = time.time() + timeout
        last = "no probe yet"
        while time.time() < deadline:
            ok, last = _exec_probe(name, port, health_path)
            if ok:
                blocked, bdetail = _exec_outbound_blocked(name)
                verdict = ok and blocked
                return verdict, (f"healthy under --network none ({last}); {bdetail}")
            time.sleep(1)
        return False, f"container {name} never became healthy: {last}"
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)


def main(argv=None):
    ap = argparse.ArgumentParser(description="No-network smoke harness")
    ap.add_argument("--target-url")
    ap.add_argument("--expect-outbound-blocked", action="store_true")
    ap.add_argument("--docker-image")
    ap.add_argument("--docker-cmd")
    ap.add_argument("--volume", action="append", default=[], metavar="HOST:CONT", help="repeatable docker -v mount")
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--health-path", default="/healthz")
    args = ap.parse_args(argv)
    did_something = False
    failed = False
    if args.docker_image:
        did_something = True
        if not args.docker_cmd:
            print("FAIL --docker-image requires --docker-cmd")
            return 2
        ok, detail = run_docker(args.docker_image, args.docker_cmd, args.port, args.health_path, volumes=args.volume)
        if ok is None:
            print(f"UNAVAILABLE docker mode: {detail}")
            return 2
        print(f"{'PASS' if ok else 'FAIL'} docker --network none: {detail}")
        failed = failed or not ok
    if args.target_url:
        did_something = True
        ok, detail = probe_target(args.target_url)
        print(f"{'PASS' if ok else 'FAIL'} target {args.target_url}: {detail}")
        failed = failed or not ok
    if args.expect_outbound_blocked:
        did_something = True
        ok, detail = probe_outbound_blocked()
        print(f"{'PASS' if ok else 'FAIL'} outbound-blocked: {detail}")
        failed = failed or not ok
    if not did_something:
        ap.print_help()
        return 2
    print(json.dumps({"mode": "docker" if args.docker_image else "probe", "result": "FAIL" if failed else "PASS"}))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
