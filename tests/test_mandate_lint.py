import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "steward"))
from mandate_lint import lint_paths, lint_text, main as lint_main  # noqa: E402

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

    # --- false-positive guards: generic prose must stay clean ---
    def test_generic_prose_no_false_positives(self):
        prose = (
            "\nReaction to findings matters. Journalism is out of scope.\n"
            "A password is never written down. Wait for 2 reviewers.\n"
            "Keep one record per entry. Probe the service on localhost.\n"
        )
        self.assertEqual(lint_text(GOOD + prose, "planner"), [])

    def test_react_as_verb_is_strictly_flagged_documented(self):
        # Keyword lint cannot tell the verb from the stack name; generic
        # mandates reword to "respond". Pinned so loosening is deliberate.
        self.assertIn("stack-term", rules(GOOD + "\nYou must react to findings.\n"))

    # --- false-negative regressions ---
    def test_plural_domain_term_flagged(self):
        self.assertIn("domain-term", rules(GOOD + "\nHandle wallets and hospitals.\n"))

    def test_glued_stack_term_flagged(self):
        self.assertIn("stack-term", rules(GOOD + "\nBuilt with ReactJS.\n"))

    def test_slash_dates_flagged(self):
        self.assertIn("slash-date", rules(GOOD + "\nDue 2027/01/15.\n"))
        self.assertIn("slash-date", rules(GOOD + "\nDue 01/15/2027.\n"))

    def test_bare_host_and_localhost_port_flagged(self):
        self.assertIn("endpoint-host", rules(GOOD + "\nSee example.com/x.\n"))
        self.assertIn("endpoint-host", rules(GOOD + "\nCall localhost:8080/healthz.\n"))

    def test_spelled_out_quantity_flagged(self):
        self.assertIn("task-quantity", rules(GOOD + "\nSupport five thousand users.\n"))

    def test_digit_singular_quantity_flagged(self):
        self.assertIn("task-quantity", rules(GOOD + "\nSupport 5000 user.\n"))

    def test_fenced_heading_does_not_satisfy_section(self):
        bad = GOOD.replace("## Inputs\nThe brief.\n", "```\n## Inputs\nfake\n```\n")
        self.assertIn("missing-section", rules(bad))

    def test_seat_in_body_does_not_satisfy_frontmatter(self):
        bad = GOOD.replace("seat: planner\n", "") + "\nExample:\nseat: planner\n"
        self.assertIn("missing-seat", rules(bad))

    def test_combined_heading_satisfies_neither_section(self):
        bad = GOOD.replace("## Inputs\nThe brief.\n## Outputs\nA ladder.\n",
                           "## Inputs and Outputs\nBoth.\n")
        missing = [v for v in lint_text(bad, "planner") if v[1] == "missing-section"]
        self.assertEqual(len(missing), 2)

    def test_negated_escalation_flagged(self):
        bad = GOOD.replace("Stop and escalate when capped.",
                           "Never stop; never escalate, keep going.")
        found = rules(bad)
        self.assertIn("escalation-no-stop", found)
        self.assertIn("escalation-no-escalate", found)

    def test_empty_directory_is_error_not_vacuous_pass(self):
        with tempfile.TemporaryDirectory() as td:
            results, err = lint_paths([td])
            self.assertIsNone(results)
            self.assertIn("no mandate files", err)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(lint_main([td]), 2)

    def test_cap_digit_without_cap_wording_flagged(self):
        bad = GOOD.replace("At most 2 replans per stage.",
                           "Format version 2 applies; replans as needed for 3 reviewers.")
        self.assertIn("repair-cap-not-numeric", rules(bad))


if __name__ == "__main__":
    unittest.main()
