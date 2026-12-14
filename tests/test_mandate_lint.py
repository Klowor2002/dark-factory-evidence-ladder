import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "steward"))
from mandate_lint import lint_text  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

GOOD = """---
seat: planner
version: 1
---
# Seat mandate: Planner
## Role
Plans the work.
## Inputs
The brief.
## Outputs
A ladder.
## Evidence duties
Record hashes.
## Repair caps
At most 2 replans per stage.
## Escalation
Stop and escalate when capped.
"""


def rules(text, stem="planner"):
    return {r for _, r, _ in lint_text(text, stem)}


class TestMandateLint(unittest.TestCase):
    def test_good_fixture_passes(self):
        self.assertEqual(lint_text(GOOD, "planner"), [])

    def test_repo_mandates_pass(self):
        for stem in ("planner", "builder", "breaker", "steward"):
            text = (ROOT / "mandates" / f"{stem}.md").read_text(encoding="utf-8")
            self.assertEqual(lint_text(text, stem), [], stem)

    def test_missing_section_flagged(self):
        self.assertIn("missing-section", rules(GOOD.replace("## Inputs\nThe brief.\n", "")))

    def test_seat_mismatch_flagged(self):
        self.assertIn("seat-mismatch", rules(GOOD, stem="builder"))

    def test_missing_seat_flagged(self):
        self.assertIn("missing-seat", rules(GOOD.replace("seat: planner\n", "")))

    def test_domain_term_flagged(self):
        self.assertIn("domain-term", rules(GOOD + "\nHandle patient records.\n"))

    def test_stack_term_flagged(self):
        self.assertIn("stack-term", rules(GOOD + "\nBuilt with React.\n"))

    def test_url_flagged(self):
        self.assertIn("url", rules(GOOD + "\nSee https://example.invalid/x.\n"))

    def test_email_flagged(self):
        self.assertIn("email", rules(GOOD + "\nWrite to a@example.invalid.\n"))

    def test_ipv4_flagged(self):
        self.assertIn("ipv4", rules(GOOD + "\nCall 10.1.2.3.\n"))

    def test_iso_date_flagged(self):
        self.assertIn("iso-date", rules(GOOD + "\nDue 2027-01-15.\n"))

    def test_named_date_flagged(self):
        self.assertIn("named-date", rules(GOOD + "\nDue 15 January 2027.\n"))

    def test_credential_assignment_flagged(self):
        self.assertIn("credential-assign", rules(GOOD + "\napi_key = abc123\n"))

    def test_hex_address_flagged(self):
        self.assertIn("hex-address", rules(GOOD + "\nSend to 0xdeadbeefcafe.\n"))

    def test_task_quantity_flagged(self):
        self.assertIn("task-quantity", rules(GOOD + "\nSupport 5000 users.\n"))

    def test_placeholder_flagged(self):
        self.assertIn("placeholder", rules(GOOD + "\nHandle <TASK fairs>.\n"))

    def test_repair_cap_without_digit_flagged(self):
        bad = GOOD.replace("At most 2 replans per stage.", "Replans as needed.")
        self.assertIn("repair-cap-not-numeric", rules(bad))

    def test_escalation_without_stop_flagged(self):
        bad = GOOD.replace("Stop and escalate when capped.", "Escalate when capped.")
        self.assertIn("escalation-no-stop", rules(bad))


if __name__ == "__main__":
    unittest.main()
