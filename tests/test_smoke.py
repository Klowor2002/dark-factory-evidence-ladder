import socket
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "steward"))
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


if __name__ == "__main__":
    unittest.main()
