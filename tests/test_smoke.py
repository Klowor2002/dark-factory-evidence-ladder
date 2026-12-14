import contextlib
import io
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "steward"))
import smoke_no_network as smoke  # noqa: E402
from smoke_no_network import probe_outbound_blocked, probe_target  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestSmoke(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "examples" / "demo_service.py"), "--port", str(self.port)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/healthz", timeout=1) as r:
                    if r.status == 200:
                        break
            except OSError:
                time.sleep(0.2)

    def tearDown(self):
        self.proc.terminate()
        self.proc.wait(timeout=5)

    def test_probe_live_service_passes(self):
        ok, detail = probe_target(f"http://127.0.0.1:{self.port}/healthz")
        self.assertTrue(ok, detail)
        self.assertIn("200", detail)

    def test_probe_dead_port_fails_cleanly(self):
        ok, detail = probe_target(f"http://127.0.0.1:{free_port()}/healthz", timeout=2)
        self.assertFalse(ok)
        self.assertIn("probe failed", detail)

    def test_probe_wrong_path_fails(self):
        ok, _ = probe_target(f"http://127.0.0.1:{self.port}/nope")
        self.assertFalse(ok)

    def test_outbound_probe_returns_verdict_not_exception(self):
        # Local (non-isolated) runs legitimately report reachable; the
        # contract is a boolean verdict + detail, never an exception.
        ok, detail = probe_outbound_blocked(timeout=2)
        self.assertIsInstance(ok, bool)
        self.assertTrue(detail)


class TestSmokeRobustness(unittest.TestCase):
    def test_probe_target_invalid_url_returns_false_not_raise(self):
        for bad_url in ("not-a-url", "://bad"):
            ok, detail = probe_target(bad_url, timeout=1)
            self.assertFalse(ok, bad_url)
            self.assertIn("probe failed", detail)

    def test_probe_target_timeout_against_hanging_server(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        def hold():
            try:
                conn, _ = srv.accept()
                time.sleep(3)
                conn.close()
            except OSError:
                pass

        thread = threading.Thread(target=hold, daemon=True)
        thread.start()
        start = time.time()
        ok, detail = probe_target(f"http://127.0.0.1:{port}/healthz", timeout=1)
        elapsed = time.time() - start
        srv.close()
        self.assertFalse(ok, detail)
        self.assertLess(elapsed, 4)

    def test_main_no_args_returns_2(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(smoke.main([]), 2)

    def test_main_docker_without_cmd_returns_2(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(smoke.main(["--docker-image", "python:3.12-alpine"]), 2)
            self.assertEqual(smoke.main(["--docker-image", "python:3.12-alpine", "--docker-cmd", ""]), 2)

    def test_main_nonpositive_timeout_returns_2(self):
        with contextlib.redirect_stdout(io.StringIO()):
            code = smoke.main(["--docker-image", "img", "--docker-cmd", "true", "--timeout", "0"])
        self.assertEqual(code, 2)

    def test_exec_probe_timeout_returns_false_not_raise(self):
        with mock.patch.object(smoke.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired(["docker"], 15)):
            ok, detail = smoke._exec_probe("c", 1234, "/healthz")
        self.assertFalse(ok)
        self.assertIn("timed out", detail)

    def test_exec_outbound_timeout_is_inconclusive_false(self):
        with mock.patch.object(smoke.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired(["docker"], 15)):
            ok, detail = smoke._exec_outbound_blocked("c")
        self.assertFalse(ok)
        self.assertIn("inconclusive", detail)

    def test_outbound_missing_python3_falls_back_to_nc(self):
        def fake_run(argv, **kwargs):
            tool = argv[3] if len(argv) > 3 else ""
            if tool == "python3":
                return mock.Mock(returncode=127, stdout="",
                                  stderr="executable file not found in $PATH")
            if tool == "nc":
                return mock.Mock(returncode=1, stdout="",
                                  stderr="nc: connect: Network is unreachable")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(smoke.subprocess, "run", side_effect=fake_run):
            blocked, detail = smoke._exec_outbound_blocked("c")
        self.assertTrue(blocked, detail)
        self.assertIn("nc probe", detail)

    def test_outbound_no_probe_tool_is_inconclusive_not_blocked(self):
        def fake_run(argv, **kwargs):
            return mock.Mock(returncode=127, stdout="",
                             stderr="executable file not found in $PATH")

        with mock.patch.object(smoke.subprocess, "run", side_effect=fake_run):
            blocked, detail = smoke._exec_outbound_blocked("c")
        self.assertFalse(blocked, detail)
        self.assertIn("inconclusive", detail)

    def test_outbound_nc_success_means_not_isolated(self):
        def fake_run(argv, **kwargs):
            tool = argv[3] if len(argv) > 3 else ""
            if tool == "python3":
                return mock.Mock(returncode=127, stdout="",
                                  stderr="executable file not found in $PATH")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(smoke.subprocess, "run", side_effect=fake_run):
            blocked, detail = smoke._exec_outbound_blocked("c")
        self.assertFalse(blocked, detail)
        self.assertIn("SUCCEEDED", detail)

    def test_run_docker_unavailable_when_daemon_down(self):
        with mock.patch.object(smoke, "docker_available", return_value=False):
            ok, detail = smoke.run_docker("img", "true", 18080)
        self.assertIsNone(ok)
        self.assertIn("unavailable", detail)

    def test_run_docker_run_timeout_is_unavailable(self):
        with mock.patch.object(smoke, "docker_available", return_value=True), \
                mock.patch.object(smoke.subprocess, "run",
                                  side_effect=subprocess.TimeoutExpired(["docker"], 30)):
            ok, detail = smoke.run_docker("img", "true", 18080)
        self.assertIsNone(ok)
        self.assertIn("timed out", detail)

    def test_run_docker_early_exit_detected(self):
        def fake_run(argv, **kwargs):
            result = mock.Mock(returncode=0, stdout="", stderr="")
            if argv[1:2] == ["run"]:
                return result
            if argv[1:2] == ["inspect"]:
                return mock.Mock(returncode=0, stdout="false 3\n", stderr="")
            if argv[1:2] == ["logs"]:
                return mock.Mock(returncode=0, stdout="boom on start\n", stderr="")
            return result

        with mock.patch.object(smoke, "docker_available", return_value=True), \
                mock.patch.object(smoke.subprocess, "run", side_effect=fake_run):
            ok, detail = smoke.run_docker("img", "exit 3", 18080, timeout=30)
        self.assertFalse(ok)
        self.assertIn("exited early", detail)
        self.assertIn("exit=3", detail)


def _docker_image_present(image):
    try:
        r = subprocess.run(["docker", "image", "inspect", image],
                           capture_output=True, timeout=15)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@unittest.skipUnless(smoke.docker_available(), "docker daemon unavailable")
class TestSmokeDocker(unittest.TestCase):
    IMAGE = "python:3.12-alpine"

    def require_image(self):
        if not _docker_image_present(self.IMAGE):
            self.skipTest(f"docker image {self.IMAGE} not present locally")

    def test_docker_missing_image_is_unavailable(self):
        ok, detail = smoke.run_docker("python:3.12-alpine-does-not-exist-xyz", "true",
                                      free_port(), timeout=10)
        self.assertIsNone(ok, detail)

    def test_docker_failing_cmd_exits_early_fast(self):
        self.require_image()
        start = time.time()
        ok, detail = smoke.run_docker(self.IMAGE, "exit 3", free_port(), timeout=30)
        self.assertFalse(ok, detail)
        self.assertIn("exited early", detail)
        self.assertLess(time.time() - start, 25)

    def test_docker_missing_entrypoint_binary_exits_early(self):
        self.require_image()
        ok, detail = smoke.run_docker(self.IMAGE, "/definitely/missing-binary-xyz",
                                      free_port(), timeout=30)
        self.assertFalse(ok, detail)
        self.assertIn("exited early", detail)

    def test_docker_healthy_demo_service(self):
        self.require_image()
        port = free_port()
        ok, detail = smoke.run_docker(
            self.IMAGE, f"python3 /app/demo_service.py --port {port}", port, timeout=30,
            volumes=(f"{ROOT / 'examples'}:/app:ro",))
        if ok is None:
            self.skipTest(f"docker unavailable for healthy probe: {detail}")
        self.assertTrue(ok, detail)


if __name__ == "__main__":
    unittest.main()
