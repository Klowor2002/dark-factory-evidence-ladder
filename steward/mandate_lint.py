#!/usr/bin/env python3
"""Deterministic mandate lint: generic mandates only.

Flags task-specific detail in seat mandates: concrete domains, stacks,
dates, endpoints, credential material, and task-shaped quantities.
Stdlib only. Exit 0 = clean, 1 = violations, 2 = usage/IO error.
"""
import re
import sys
from pathlib import Path

REQUIRED_SECTIONS = ["role", "inputs", "outputs", "evidence duties", "repair caps", "escalation"]

DOMAIN_TERMS = [
    "blockchain", "cryptocurrency", "ethereum", "bitcoin", "defi", "nft",
    "wallet", "healthcare", "medical", "patient", "diagnosis", "hospital",
    "ecommerce", "e-commerce", "checkout", "shopping", "invoice", "banking",
    "loan", "insurance", "fintech", "edtech",
]
STACK_TERMS = [
    "react", "vue", "angular", "django", "flask", "fastapi", "laravel",
    "javascript", "typescript", "postgres", "postgresql", "mysql",
    "mongodb", "redis", "kafka", "springboot",
]
QUANTITY_UNITS = [
    "users", "customers", "patients", "orders", "students", "products",
    "records", "requests", "items", "accounts", "transactions",
]

RULES = []
def _rule(name, pattern, msg, flags=0):
    RULES.append((name, re.compile(pattern, flags), msg))

for term in DOMAIN_TERMS:
    _rule("domain-term", r"\b" + re.escape(term) + r"\b", f"task-domain term {term!r} is not generic", re.IGNORECASE)
for term in STACK_TERMS:
    _rule("stack-term", r"\b" + re.escape(term) + r"\b", f"stack term {term!r} presumes an implementation choice", re.IGNORECASE)
_rule("url", r"https?://\S+", "URL endpoints are task-specific")
_rule("email", r"[\w.+-]+@[\w-]+\.[\w.]+", "email address is task-specific")
_rule("ipv4", r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "IP address is task-specific")
_rule("hex-address", r"\b0x[0-9a-fA-F]{8,}\b", "hex address material is task-specific")
_rule("long-hex", r"\b[0-9a-fA-F]{40,}\b", "long hex material is task-specific")
_rule("iso-date", r"\b\d{4}-\d{2}-\d{2}\b", "calendar date is task-specific")
_rule("named-date", r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{4}\b", "calendar date is task-specific")
_rule("credential-assign", r"\b(?:api[_-]?key|password|passwd|secret|access[_-]?token)\s*[:=]\s*\S+", "credential assignment is never generic")
_rule("placeholder", r"<\s*(?:TASK|YOUR_|INSERT_)|YOUR_(?:TASK|NAME|KEY)|\{\{\s*task", "unfilled placeholder is not a generic mandate", re.IGNORECASE)
for unit in QUANTITY_UNITS:
    _rule("task-quantity", r"\b\d[\d,]*\s+" + unit + r"\b", f"task-shaped quantity ({unit}) presumes the assignment", re.IGNORECASE)


def _section_body(text, name):
    m = re.search(r"^#{1,6}\s+.*" + re.escape(name) + r".*$", text, re.IGNORECASE | re.MULTILINE)
    if not m:
        return None
    rest = text[m.end():]
    nxt = re.search(r"^#{1,6}\s+", rest, re.MULTILINE)
    return rest[:nxt.start()] if nxt else rest


def lint_text(text, filename_stem):
    violations = []  # (line_no, rule, message); line 0 = file-level
    lines = text.splitlines()
    for name in REQUIRED_SECTIONS:
        if not re.search(r"^#{1,6}\s+.*" + re.escape(name) + r".*$", text, re.IGNORECASE | re.MULTILINE):
            violations.append((0, "missing-section", f"missing required section: {name}"))
    m = re.search(r"^seat:\s*(\S+)\s*$", text, re.MULTILINE)
    if not m:
        violations.append((0, "missing-seat", "missing frontmatter 'seat:' line"))
    elif m.group(1).lower() != filename_stem.lower():
        violations.append((0, "seat-mismatch", f"seat {m.group(1)!r} does not match file stem {filename_stem!r}"))
    caps = _section_body(text, "repair caps")
    if caps is not None and not re.search(r"\b\d+\b", caps):
        violations.append((0, "repair-cap-not-numeric", "repair caps section must state numeric caps"))
    esc = _section_body(text, "escalation")
    if esc is not None:
        if not re.search(r"\bstop\b", esc, re.IGNORECASE):
            violations.append((0, "escalation-no-stop", "escalation section must state a stop condition"))
        if not re.search(r"escalat", esc, re.IGNORECASE):
            violations.append((0, "escalation-no-escalate", "escalation section must name escalation"))
    for i, line in enumerate(lines, 1):
        for rule, pattern, msg in RULES:
            if pattern.search(line):
                violations.append((i, rule, msg))
    return violations


def lint_paths(paths):
    files = []
    for p in paths:
        path = Path(p)
        if path.is_dir():
            files.extend(sorted(path.glob("*.md")))
        elif path.is_file():
            files.append(path)
        else:
            return None, f"no such file or directory: {p}"
    results = {}
    for f in files:
        try:
            text = f.read_text(encoding="utf-8")
        except OSError as e:
            return None, f"cannot read {f}: {e}"
        results[str(f)] = lint_text(text, f.stem)
    return results, None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        repo_root = Path(__file__).resolve().parent.parent
        argv = [str(repo_root / "mandates")]
    results, err = lint_paths(argv)
    if err:
        print(f"ERROR {err}")
        return 2
    total = 0
    for fname in sorted(results):
        for line_no, rule, msg in results[fname]:
            loc = f"{fname}:{line_no}" if line_no else fname
            print(f"FAIL {loc} [{rule}] {msg}")
            total += 1
        if not results[fname]:
            print(f"PASS {fname}")
    print(f"mandate-lint: {len(results)} file(s), {total} violation(s)")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
