#!/usr/bin/env python3
"""Unused-dependency gate (I153 — the unused top-level requirement detector).

The 2026-12-08 build review's issue #153: requirements.txt pinned
lazy-importer==0.1.0 as a TOP-LEVEL requirement, but no code, script or test
imports it — an unused third-party package is pure supply-chain risk: its
install hooks run on every setup, on every machine and CI runner, for no
benefit. This gate sits ALONGSIDE the A20 dependency/license audit
(scripts/audit_deps.py, detectors D1–D5): additive, it never touches the A20
audit or its seeded control's semantics.

The rule (issue #153): EVERY top-level requirement must be imported somewhere
in src/ scripts/ tests/, or appear in the ALLOWLIST below WITH a documented
reason (a runtime plugin, a build tool, …). Transitive-closure locks — pins
recorded under a comment block OPENING with "# transitive closure" (the
lock-what-you-don't-import-directly discipline) — are exempt from the import
rule: they are what the resolver pulls in through the direct pins, locked at
build time by D1 (audit_deps.py) and scripts/constraints.txt, and their
section comment names the parent that needs them.

The I153 finding this gate was born from: lazy-importer==0.1.0 sat in the S3
DIRECT block (added at S3 with the keyring closure, commit 1e04f07) while
being importlib_metadata's own transitive — its METADATA declares
"Requires-Dist: lazy-importer>=0.1; python_version < \"3.15\"", active on the
project's Python 3.11 (pip check clean; the fresh-venv resolve report
docs/evidence/I153/resolve-report.json installs it with the top-level pin
removed). The fix DEMOTES the pin into the transitive-closure section it
belongs in: the top-level requirement is gone; the LOCK stays (deleting it
would leave a real transitive unpinned — the exact anti-pattern the I148
constraints file exists to prevent).

Exit semantics (written down, asserted exactly by the tests):
  0    the audited tree is CLEAN (real mode); impossible in seeded mode.
  1    VIOLATIONS FOUND: in seeded mode this is the control TRIPPING as
       expected (recorded as negative-control evidence); in real mode it is
       a genuine failure.
  2    seeded mode only: the gate FAILED TO TRIP or MISDETECTED — the check
       itself is broken (a real failure).

Modes:
  python scripts/audit_unused_deps.py
          audit the real tree. Exit 0 iff clean.
  python scripts/audit_unused_deps.py --seed-violation [--write-evidence DIR]
          NEGATIVE CONTROL: a synthetic requirements file carrying a fake
          unused pin (acme-unused-fake-plugin==1.2.3: top-level, imported
          nowhere, no allow-list entry) plus three non-violating controls —
          an imported pin, a transitive-closure lock and an allow-listed pin
          with a reason. The fake unused pin MUST trip the gate and the three
          controls MUST NOT: exit 1 with the violation named = the control
          TRIPPED (expected); exit 2 = a broken gate.
"""
from __future__ import annotations

import argparse
import platform
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = [ROOT / "src", ROOT / "scripts", ROOT / "tests"]

# Package names whose import name is not the mechanical underscore form of
# the pin (PEP 503 canonicalisation turns both into the same key).
IMPORT_ALIASES: dict[str, list[str]] = {
    "llama-cpp-python": ["llama_cpp"],
}

# The documented allow-list: a top-level requirement that nothing imports,
# WITH the reason it is allowed to stay (issue #153: "appear in an allow-list
# with a reason (e.g. a runtime plugin, a build tool)"). Every entry cites
# where the package is actually used; an entry with no real reason is the
# smell this list must never become.
ALLOWLIST: dict[str, str] = {
    "ruff": "build tool: the lint gate runs the ruff CLI (scripts/test.sh, "
            "--no-cache) — nothing imports it",
    "mypy": "build tool: the type gate runs the mypy CLI (scripts/test.sh, "
            "--no-incremental) — nothing imports it",
    "python-multipart": "runtime plugin: starlette's form decoder (starlette's "
            "own docs: \"Required if you want to support form parsing, with "
            "request.form()\"), discovered and loaded via importlib.metadata "
            "when a form body is parsed — the approve/execute web forms' "
            "decoder; src/ never imports it directly",
    "opentelemetry-api": "fastapi's pinned transitive and the documented D3a "
            "exception in scripts/audit_deps.py: an API shim src/ never "
            "imports, pinned because its upstream release once broke every "
            "HTTP request on a fresh CI resolve (the requirements.txt pin note)",
    "types-PyYAML": "type-checking input: mypy's PyYAML stubs for the yaml "
            "config schemas (languages/gmail) — read by the type checker, "
            "never imported at runtime",
}

TRANSITIVE_MARK = re.compile(r"^#\s*transitive\s+closure\b", re.IGNORECASE)
PIN_RE = re.compile(r"([A-Za-z0-9._-]+)==(\S+)")
IMPORT_RE = r"(?m)^[ \t]*(?:import|from)[ \t]+{name}\b"


def canon(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name or "").strip().lower()


# the allow-list is addressed by canonical name (types-PyYAML -> types-pyyaml),
# so a pin's spelling in requirements.txt can never dodge or break its entry
ALLOWLIST = {canon(k): reason for k, reason in ALLOWLIST.items()}


def import_candidates(name: str) -> list[str]:
    base = re.sub(r"[-_.]+", "_", name).lower()
    return sorted({base, *IMPORT_ALIASES.get(canon(name), [])})


def read_pins_with_sections(requirements: Path) -> list[tuple[str, str, bool]]:
    """[(name, version, is_closure_lock)] for every pin line. The section is
    decided by the comment BLOCK above the pins: a block whose text contains
    "transitive closure" marks everything below it (until the next block) as
    a closure lock, mirroring the file's documented organization ("Direct
    pins first; then the FULL resolved transitive closure")."""
    pins: list[tuple[str, str, bool]] = []
    section_is_lock = False
    block: list[str] = []
    for raw in requirements.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("#"):
            block.append(line)
            continue
        if not line:
            continue
        m = PIN_RE.fullmatch(line)
        if not m:
            continue  # flags and non-pin lines are not this gate's business
        if block:
            # a block OPENING with "# transitive closure" starts a lock
            # section (a mid-sentence mention elsewhere — the file header's
            # "the FULL resolved transitive closure" — is prose, not a mark)
            section_is_lock = any(TRANSITIVE_MARK.match(b) for b in block)
            block = []
        pins.append((m.group(1), m.group(2), section_is_lock))
    return pins


def scan_imports(scan_dirs: list[Path], names: list[str],
                 base: Path) -> dict[str, list[str]]:
    """The files where each import name is imported (import X / from X
    import …) — the real source tree, not a metadata wish list."""
    pats = {n: re.compile(IMPORT_RE.format(name=re.escape(n))) for n in names}
    hits: dict[str, list[str]] = {n: [] for n in names}
    for d in scan_dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.py")):
            text = p.read_text(encoding="utf-8", errors="replace")
            rel = str(p.relative_to(base))
            for n, pat in pats.items():
                if pat.search(text):
                    hits[n].append(rel)
    return hits


def run_gate(requirements: Path, scan_dirs: list[Path],
             allowlist: dict[str, str], base: Path) -> tuple[list[str], dict]:
    """One code path for the real tree and the seeded control — only the
    inputs differ (the audit_deps.py pattern)."""
    problems: list[str] = []
    pins = read_pins_with_sections(requirements)
    top = [(n, v) for n, v, is_lock in pins if not is_lock]
    locks = [(n, v) for n, v, is_lock in pins if is_lock]

    candidates = sorted({c for n, _ in top for c in import_candidates(n)})
    hits = scan_imports(scan_dirs, candidates, base)

    imported: list[str] = []
    allowlisted: list[str] = []
    flagged: list[str] = []
    for n, v in sorted(top, key=lambda kv: canon(kv[0])):
        if any(hits.get(c) for c in import_candidates(n)):
            imported.append(f"{n}=={v}")
            continue
        key = canon(n)
        if key in allowlist:
            allowlisted.append(f"{n}=={v}")
            continue
        flagged.append(f"{n}=={v}")
        problems.append(
            f"U1: top-level requirement {n}=={v} is imported nowhere in "
            "src/scripts/tests and carries no allow-list reason — an unused "
            "third-party pin is pure supply-chain risk (its install hooks "
            "run on every setup, on every machine and CI runner, for no "
            "benefit)")

    report = {
        "top_level": {"total": len(top), "imported": imported,
                      "allowlisted": allowlisted, "flagged": flagged},
        "closure_locks": [f"{n}=={v}" for n, v in
                          sorted(locks, key=lambda kv: canon(kv[0]))],
        "violations": problems,
    }
    return problems, report


# ---------------------------------------------------------------------------
# the seeded negative control: same gate, synthetic inputs
# ---------------------------------------------------------------------------

FAKE_PIN = "acme-unused-fake-plugin==1.2.3"


def seed_violation() -> tuple[list[str], dict]:
    tmp = Path(tempfile.mkdtemp(prefix="inboxpilot-unused-seed-"))
    try:
        req = tmp / "requirements.txt"
        req.write_text(
            "# direct pins of the synthetic seeded tree\n"
            "pytest==9.2.0\n"                 # imported below: must NOT trip
            "acme-allowlisted-plugin==2.0.0\n"  # allow-listed: must NOT trip
            f"{FAKE_PIN}\n"                    # SEEDED VIOLATION: must trip
            "\n"
            "# transitive closure of the synthetic stack (the lock discipline)\n"
            "acme-transitive-lock==1.0.0\n",   # a closure lock: must NOT trip
            encoding="utf-8")
        src = tmp / "src"
        src.mkdir()
        (src / "probe.py").write_text("import pytest\n", encoding="utf-8")
        allowlist = {"acme-allowlisted-plugin":
                     "runtime plugin: the seeded allow-listed control"}
        return run_gate(req, [src], allowlist, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed-violation", action="store_true",
                    help="run the negative control: a fake unused pin that "
                         "must trip the gate (and three controls that must not)")
    ap.add_argument("--write-evidence", default="",
                    help="directory for unused-gate-negative-control.txt "
                         "(seeded mode)")
    args = ap.parse_args(argv)

    header = (f"audit_unused_deps (I153 — the unused-dependency gate) — "
              f"{'SEEDED-VIOLATION NEGATIVE CONTROL' if args.seed_violation else 'real tree'}")
    lines: list[str] = [header, f"python {platform.python_version()}; root {ROOT}"]

    if args.seed_violation:
        problems, report = seed_violation()
        lines.append("")
        lines.append(f"VIOLATIONS FOUND ({len(problems)}):")
        for p in problems:
            lines.append(f"  - {p}")
        lines.append("")
        fake = [p for p in problems if "acme-unused-fake-plugin" in p]
        others = [p for p in problems if "acme-unused-fake-plugin" not in p]
        if not problems:
            lines.append(f"SEEDED CONTROL FAILED TO TRIP: the fake unused pin "
                         f"{FAKE_PIN} was NOT flagged — the gate is blind (exit 2).")
            verdict = 2
        elif len(fake) != 1 or others:
            lines.append("SEEDED CONTROL MISDETECTED: expected exactly the "
                         f"fake unused pin {FAKE_PIN} and nothing else — the "
                         "gate is broken (exit 2).")
            verdict = 2
        else:
            lines.append("seeded negative control: the fake unused pin TRIPPED "
                         "the gate; the imported pin, the transitive-closure "
                         "lock and the allow-listed pin were all correctly "
                         "NOT flagged.")
            verdict = 1
        text = "\n".join(lines) + "\n"
        if args.write_evidence:
            ev = Path(args.write_evidence)
            ev.mkdir(parents=True, exist_ok=True)
            (ev / "unused-gate-negative-control.txt").write_text(text,
                                                                 encoding="utf-8")
            text += f"wrote {ev / 'unused-gate-negative-control.txt'}\n"
        print(text, end="")
        return verdict

    problems, report = run_gate(ROOT / "requirements.txt", SCAN_DIRS,
                                ALLOWLIST, ROOT)
    top = report["top_level"]
    imported: list[str] = list(top["imported"])
    allowlisted: list[str] = list(top["allowlisted"])
    flagged: list[str] = list(top["flagged"])
    locks: list[str] = list(report["closure_locks"])
    lines.append("")
    lines.append(f"top-level requirements: {top['total']} "
                 f"({len(imported)} imported, {len(allowlisted)} allow-listed "
                 f"with reasons, {len(flagged)} flagged)")
    lines.append(f"    imported in src/scripts/tests: {', '.join(imported)}")
    lines.append("    allow-listed with reasons:")
    for entry in allowlisted:
        name = entry.split("==")[0]
        lines.append(f"      {name}: {ALLOWLIST[canon(name)]}")
    lines.append("    flagged (imported nowhere, no allow-list reason): "
                 f"{', '.join(flagged) if flagged else 'none'}")
    lines.append(f"transitive-closure locks (exempt from the import rule; "
                 f"locked by D1 + scripts/constraints.txt): {len(locks)}")
    lines.append(f"    {', '.join(locks)}")
    lines.append("")
    if problems:
        lines.append(f"VIOLATIONS FOUND ({len(problems)}):")
        for p in problems:
            lines.append(f"  - {p}")
        lines.append("")
        lines.append("audit_unused_deps: VIOLATIONS — see above.")
        verdict = 1
    else:
        lines.append("audit_unused_deps: CLEAN — every top-level requirement "
                     "is imported somewhere in src/scripts/tests or carries a "
                     "documented allow-list reason; every closure lock is "
                     "recorded under a transitive-closure comment.")
        verdict = 0
    print("\n".join(lines) + "\n", end="")
    return verdict


if __name__ == "__main__":
    sys.exit(main())
