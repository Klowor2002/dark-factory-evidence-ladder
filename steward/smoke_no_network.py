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
import os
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
    except (urllib.error.URLError, OSError, ValueError) as e:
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
    try:
        r = subprocess.run(["docker", "exec", name, "python3", "-c", py],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"exec probe timed out/failed: {e}"
    if r.returncode == 0:
        return True, "HTTP 200 via in-container loopback"
    try:
        r2 = subprocess.run(["docker", "exec", name, "wget", "-qO-", f"http://127.0.0.1:{port}{health_path}"],
                            capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"exec probe timed out/failed: {e}"
    if r2.returncode == 0:
        return True, f"HTTP 200 via in-container loopback: {r2.stdout.strip()[:120]}"
    detail = (r.stderr.strip() or r2.stderr.strip() or "exec probe failed")[:200]
    if "executable file not found" in r.stderr or "executable file not found" in r2.stderr:
        detail += " (neither python3 nor wget available in container)"
    return False, detail


def _exec_outbound_blocked(name):
    # Fail closed: a missing probe tool is inconclusive, never proof of
    # isolation. Fallback chain python3 -> nc -> wget.
    def run(argv):
        return subprocess.run(argv, capture_output=True, text=True, timeout=15)

    def inconclusive(e):
        return False, f"outbound probe inconclusive (timed out/failed): {e}"

    py = ("import socket;socket.setdefaulttimeout(3);"
          "socket.create_connection(('1.1.1.1',80))")
    try:
        r = run(["docker", "exec", name, "python3", "-c", py])
    except (OSError, subprocess.TimeoutExpired) as e:
        return inconclusive(e)
    if r.returncode == 0:
        return False, "outbound connect SUCCEEDED inside container"
    if "executable file not found" not in r.stderr:
        return True, f"outbound blocked inside container: {(r.stderr.strip().splitlines() or [''])[-1][:120]}"
    try:
        r2 = run(["docker", "exec", name, "nc", "-z", "-w", "3", "1.1.1.1", "80"])
    except (OSError, subprocess.TimeoutExpired) as e:
        return inconclusive(e)
    if r2.returncode == 0:
        return False, "outbound connect SUCCEEDED inside container (nc probe)"
    if "executable file not found" not in r2.stderr:
        return True, f"outbound blocked inside container (nc probe): {(r2.stderr.strip().splitlines() or [''])[-1][:120]}"
    try:
        r3 = run(["docker", "exec", name, "wget", "-T", "3", "-O", "/dev/null", "http://1.1.1.1/"])
    except (OSError, subprocess.TimeoutExpired) as e:
        return inconclusive(e)
    if r3.returncode == 0:
        return False, "outbound connect SUCCEEDED inside container (wget probe)"
    if "executable file not found" in r3.stderr:
        return False, "outbound probe inconclusive: no python3/nc/wget in container"
    err = r3.stderr.lower()
    if "awaiting response" in err or "http/" in err:
        return False, "outbound connect SUCCEEDED inside container (wget got HTTP response)"
    if any(tok in err for tok in ("can't connect", "cannot connect", "network is unreachable",
                                   "network unreachable", "connection refused", "timed out", "timeout")):
        return True, f"outbound blocked inside container (wget probe): {(r3.stderr.strip().splitlines() or [''])[-1][:120]}"
    return False, f"outbound probe inconclusive (wget error): {(r3.stderr.strip().splitlines() or [''])[-1][:120]}"


def _container_state(name):
    """(running, exit_code, detail); running None if inspect itself fails."""
    try:
        r = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}} {{.State.ExitCode}}", name],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, None, f"inspect failed: {e}"
    if r.returncode != 0:
        return None, None, r.stderr.strip()[:200]
    parts = r.stdout.strip().split()
    running = parts[0] == "true" if parts else False
    try:
        code = int(parts[1]) if len(parts) > 1 else None
    except ValueError:
        code = None
    return running, code, ""


def _container_logs(name):
    try:
        r = subprocess.run(["docker", "logs", "--tail", "20", name],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (r.stdout + r.stderr).strip()[-300:]


def run_docker(image, cmd, port, health_path="/healthz", timeout=60, volumes=()):
    """Start cmd under --network none; returns (ok, detail). ok None = unavailable.

    No --rm: an exited container stays inspectable so a start command
    that fails immediately (nonzero exit / missing entrypoint) is
    reported fast with its logs instead of burning the whole health
    timeout against a vanished container. Removed in `finally`.
    """
    if not docker_available():
        return None, "docker daemon unavailable"
    name = f"steward-smoke-{os.getpid()}-{int(time.time() * 1e6) % 10**12}"
    argv = ["docker", "run", "-d", "--network", "none", "--name", name]
    for v in volumes:
        argv += ["-v", v]
    argv += [image, "sh", "-c", cmd]
    try:
        run = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"docker run timed out/failed: {e}"
    if run.returncode != 0:
        return None, f"docker run failed (image present?): {run.stderr.strip()[:300]}"
    try:
        deadline = time.time() + timeout
        last = "no probe yet"
        while time.time() < deadline:
            running, exit_code, sdetail = _container_state(name)
            if running is False or running is None:
                logs = _container_logs(name)
                return False, (f"container exited early (exit={exit_code}): "
                               f"{sdetail or logs or 'no logs'}")
            ok, last = _exec_probe(name, port, health_path)
            if ok:
                blocked, bdetail = _exec_outbound_blocked(name)
                verdict = ok and blocked
                return verdict, (f"healthy under --network none ({last}); {bdetail}")
            time.sleep(1)
        return False, f"container {name} never became healthy: {last}"
    finally:
        try:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(description="No-network smoke harness")
    ap.add_argument("--target-url")
    ap.add_argument("--expect-outbound-blocked", action="store_true")
    ap.add_argument("--docker-image")
    ap.add_argument("--docker-cmd")
    ap.add_argument("--volume", action="append", default=[], metavar="HOST:CONT", help="repeatable docker -v mount")
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--health-path", default="/healthz")
    ap.add_argument("--timeout", type=float, default=60, help="docker health-wait seconds")
    args = ap.parse_args(argv)
    did_something = False
    failed = False
    if args.docker_image:
        did_something = True
        if not args.docker_cmd:
            print("FAIL --docker-image requires --docker-cmd")
            return 2
        if args.timeout <= 0:
            print("FAIL --timeout must be positive")
            return 2
        ok, detail = run_docker(args.docker_image, args.docker_cmd, args.port, args.health_path,
                                timeout=args.timeout, volumes=args.volume)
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
