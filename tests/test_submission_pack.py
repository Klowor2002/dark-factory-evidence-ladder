import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "steward"))
from mandate_lint import RULES  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class TestSubmissionPackGeneric(unittest.TestCase):
    def test_submission_templates_carry_no_lint_flagged_terms(self):
        pack = ROOT / "submission"
        files = sorted(pack.glob("*.md"))
        self.assertTrue(files, "submission pack skeleton is missing")
        hits = []
        for f in files:
            for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                for rule, pattern, msg in RULES:
                    if pattern.search(line):
                        hits.append(f"{f.name}:{i} [{rule}] {msg}: {line.strip()[:80]}")
        self.assertEqual(hits, [])
