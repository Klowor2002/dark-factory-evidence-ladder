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
    _rule("domain-term", r"\b" + re.escape(term) + r"(?:s|es)?\b", f"task-domain term {term!r} is not generic", re.IGNORECASE)
for term in STACK_TERMS:
    _rule("stack-term", r"\b" + re.escape(term) + r"(?:js|s|es)?\b", f"stack term {term!r} presumes an implementation choice", re.IGNORECASE)
_rule("url", r"https?://\S+", "URL endpoints are task-specific")
_rule("email", r"[\w.+-]+@[\w-]+\.[\w.]+", "email address is task-specific")
_rule("ipv4", r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "IP address is task-specific")
_rule("hex-address", r"\b0x[0-9a-fA-F]{8,}\b", "hex address material is task-specific")
_rule("long-hex", r"\b[0-9a-fA-F]{40,}\b", "long hex material is task-specific")
_rule("iso-date", r"\b\d{4}-\d{2}-\d{2}\b", "calendar date is task-specific")
_rule("slash-date", r"\b\d{4}/\d{1,2}/\d{1,2}\b|\b\d{1,2}/\d{1,2}/\d{4}\b", "calendar date is task-specific")
_rule("named-date", r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{4}\b", "calendar date is task-specific")
_rule("endpoint-host", r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|invalid|local)\b(?:[:/]\S*)?", "host endpoint is task-specific", re.IGNORECASE)
_rule("endpoint-host", r"\blocalhost\s*:\s*\d+\b|\blocalhost\s*/\S*", "host endpoint is task-specific", re.IGNORECASE)
_rule("credential-assign", r"\b(?:api[_-]?key|password|passwd|secret|access[_-]?token)\s*[:=]\s*\S+", "credential assignment is never generic")
_rule("placeholder", r"<\s*(?:TASK|YOUR_|INSERT_)|YOUR_(?:TASK|NAME|KEY)|\{\{\s*task", "unfilled placeholder is not a generic mandate", re.IGNORECASE)
NUMBER_WORDS = r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)"
for unit in QUANTITY_UNITS:
    _rule("task-quantity", r"\b\d[\d,]*\s+" + unit + r"\b", f"task-shaped quantity ({unit}) presumes the assignment", re.IGNORECASE)
    _rule("task-quantity", r"\b(?:[2-9][\d,]*|1[\d,]+)\s+" + unit[:-1] + r"\b", f"task-shaped quantity ({unit}) presumes the assignment", re.IGNORECASE)
    _rule("task-quantity", r"\b" + NUMBER_WORDS + r"(?:\s+(?:hundred|thousand))?\s+" + unit + r"\b", f"task-shaped quantity ({unit}) presumes the assignment", re.IGNORECASE)


def _strip_fenced(text):
    """Blank fenced code blocks (line count preserved) so example
    headings/seat lines inside fences cannot satisfy structural rules."""
    out = []
    fence = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if fence is None:
            if stripped.startswith("```") or stripped.startswith("~~~"):
                fence = stripped[:3]
                out.append("")
                continue
            out.append(line)
        else:
            out.append("")
            if stripped.startswith(fence):
                fence = None
    return "\n".join(out)


_HEADING_RE = re.compile(r"^#{1,6}\s+(.*)$", re.MULTILINE)


def _qualifying_headings(stripped, name):
    """Headings naming `name` and no other required section."""
    hits = []
    for m in _HEADING_RE.finditer(stripped):
        title = m.group(1).lower()
        if name in title and sum(1 for other in REQUIRED_SECTIONS if other in title) == 1:
            hits.append(m)
    return hits


def _section_body(stripped, name):
    hits = _qualifying_headings(stripped, name)
    if not hits:
        return None
    rest = stripped[hits[0].end():]
    nxt = _HEADING_RE.search(rest)
    return rest[:nxt.start()] if nxt else rest


_CAP_NOUN = r"(?:attempts?|replans?|re-runs?|reruns?|rounds?|repairs?|retries|probes?|clarification)"
_CAP_LIMIT = r"(?:at\s+most|maximum|max|up\s+to|no\s+more\s+than|limit(?:ed)?\s+to)"


def _has_numeric_cap(caps):
    for line in caps.splitlines():
        low = line.lower()
        if re.search(_CAP_LIMIT + r"\b[^0-9]{0,24}\b\d+\b", low):
            return True
        if re.search(r"\b\d+\s+" + _CAP_NOUN + r"\b", low):
            return True
        if re.search(r"\bzero\s+(?:self-)?" + _CAP_NOUN, low):
            return True
    return False


_NEGATIONS = {"never", "not", "no", "cannot", "can't", "don't", "doesn't", "mustn't", "shouldn't"}


def _has_positive_occurrence(section, pattern):
    for m in re.finditer(pattern, section, re.IGNORECASE):
        preceding = re.findall(r"[a-z']+", section[:m.start()].lower())[-3:]
        if not any(tok in _NEGATIONS for tok in preceding):
            return True
    return False


def lint_text(text, filename_stem):
    violations = []  # (line_no, rule, message); line 0 = file-level
    lines = text.splitlines()
    stripped = _strip_fenced(text)
    for name in REQUIRED_SECTIONS:
        if not _qualifying_headings(stripped, name):
            violations.append((0, "missing-section", f"missing required section: {name}"))
    first_heading = _HEADING_RE.search(stripped)
    preamble = stripped[:first_heading.start()] if first_heading else stripped
    m = re.search(r"^seat:\s*(\S+)\s*$", preamble, re.MULTILINE)
    if not m:
        violations.append((0, "missing-seat", "missing frontmatter 'seat:' line"))
    elif m.group(1).lower() != filename_stem.lower():
        violations.append((0, "seat-mismatch", f"seat {m.group(1)!r} does not match file stem {filename_stem!r}"))
    caps = _section_body(stripped, "repair caps")
    if caps is not None and not _has_numeric_cap(caps):
        violations.append((0, "repair-cap-not-numeric", "repair caps section must state numeric caps"))
    esc = _section_body(stripped, "escalation")
    if esc is not None:
        if not _has_positive_occurrence(esc, r"\bstop\b"):
            violations.append((0, "escalation-no-stop", "escalation section must state a stop condition"))
        if not _has_positive_occurrence(esc, r"escalat"):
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
    if not files:
        return None, "no mandate files found in: " + ", ".join(str(p) for p in paths)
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
