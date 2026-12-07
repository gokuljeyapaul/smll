#!/usr/bin/env python3
"""Evidence integrity verifier (stdlib only, Python >= 3.9) - inboxpilot.

For every docs/evidence/<slice>/summary.json:
  * every acceptance ID is known to docs/BUILD_PLAN.md and has a valid status
    (PASS | PARTIAL | NOT_RUN | BLOCKED);
  * PASS requires >= 1 test reference "junit:<path>::<testcase name>" that resolves
    to a testcase in a committed JUnit XML with no failure / error / skipped child,
    and for the plan's web-platform IDs a reference whose path contains the platform
    token;
  * the CURRENT slice's summary.json source_digest must equal the digest recomputed
    from the working tree (evidence produced from different code is stale). Earlier
    slices' summaries are historical. The current slice is milestone-status.json
    current_slice, else the newest slice with a summary;
  * PLAN_ONLY phase: no PASS may be claimed anywhere.

Usage: verify_evidence.py [--root DIR] [--print-digest]   (exit 0 = OK)
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

STATUSES = {"PASS", "PARTIAL", "NOT_RUN", "BLOCKED"}
# everything the committed evidence depends on
DIGEST_PATHS = ["src", "tests", "fixtures", "config", "scripts/model_manifest.json",
                "pyproject.toml", "requirements.txt"]


def plan_ids(root: pathlib.Path) -> dict[str, str]:
    text = (root / "docs" / "BUILD_PLAN.md").read_text(encoding="utf-8")
    ids: dict[str, str] = {}
    for m in re.finditer(r"(?m)^\|\s*(A\d{2})\s*\|\s*P[01]\s*\|\s*(\w+)\s*\|", text):
        ids[m.group(1)] = m.group(2)
    return ids


def source_digest(root: pathlib.Path) -> str:
    h = hashlib.sha256()
    files = []
    for rel in DIGEST_PATHS:
        p = root / rel
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and "node_modules" not in f.parts and "__pycache__" not in f.parts \
                        and not any(part.endswith(".egg-info") for part in f.parts):
                    # .egg-info is pip's editable-install build artifact (created by
                    # setup.sh's `pip install -e .`), not source; CI always runs setup
                    # before verify, so hashing it made the source digest
                    # environment-dependent (the folderchat lesson).
                    files.append(f)
    for f in sorted(set(files)):
        h.update(str(f.relative_to(root)).encode("utf-8") + b"\0")
        h.update(hashlib.sha256(f.read_bytes()).hexdigest().encode("ascii") + b"\n")
    return h.hexdigest()


def junit_testcase_passed(root: pathlib.Path, ref: str) -> tuple[bool, str]:
    m = re.fullmatch(r"junit:(.+?)::(.+)", ref)
    if not m:
        return False, f"malformed test reference {ref!r}"
    rel, name = m.group(1), m.group(2)
    path = root / rel
    if not path.is_file():
        return False, f"missing JUnit file {rel}"
    try:
        tree = ET.parse(str(path))
    except ET.ParseError as err:
        return False, f"unparseable JUnit {rel}: {err}"
    matched = False
    for tc in tree.iter("testcase"):
        tc_name = tc.get("name") or ""
        # a bare name matches its bare testcase AND every parametrized instance
        # (name[...] must ALL pass - the stronger, honest reading, mirroring
        # gen_s4_summary.junit_passed); a ref may also name one instance exactly.
        if (tc_name == name or tc_name.endswith("[" + name + "]")
                or tc_name.startswith(name + "[")):
            matched = True
            if any(tc.find(b) is not None for b in ("failure", "error", "skipped")):
                bad = [b for b in ("failure", "error", "skipped") if tc.find(b) is not None]
                return False, f"{rel}::{tc_name} has {bad}"
    if matched:
        return True, ""
    return False, f"testcase {name!r} not found in {rel}"


def current_slice(root: pathlib.Path) -> str | None:
    ms = root / "milestone-status.json"
    if ms.is_file():
        try:
            cur = json.loads(ms.read_text(encoding="utf-8")).get("current_slice")
            if cur:
                return cur
        except json.JSONDecodeError:
            pass
    have = sorted((root / "docs" / "evidence").glob("S*/summary.json"))
    return have[-1].parent.name if have else None


def main(argv: list[str]) -> int:
    args = list(argv[1:])
    root = pathlib.Path.cwd()
    if "--print-digest" in args:
        print(source_digest(root))
        return 0
    if "--root" in args:
        root = pathlib.Path(args[args.index("--root") + 1])

    ids = plan_ids(root)
    phase = "PLAN_ONLY"
    ms = root / "milestone-status.json"
    if ms.is_file():
        phase = json.loads(ms.read_text(encoding="utf-8")).get("phase", phase)
    problems: list[str] = []
    cur = current_slice(root)
    evidence_dir = root / "docs" / "evidence"
    for summary_path in sorted(evidence_dir.glob("*/summary.json")):
        slice_id = summary_path.parent.name
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        for aid, entry in (summary.get("acceptance") or {}).items():
            if aid not in ids:
                problems.append(f"{slice_id}/{aid}: unknown acceptance ID")
                continue
            status = entry.get("status")
            if status not in STATUSES:
                problems.append(f"{slice_id}/{aid}: invalid status {status!r}")
                continue
            refs = entry.get("tests") or []
            if status == "PASS":
                if phase == "PLAN_ONLY":
                    problems.append(f"{slice_id}/{aid}: PASS claimed in PLAN_ONLY phase")
                if not refs:
                    problems.append(f"{slice_id}/{aid}: PASS with no JUnit test references")
                    continue
                platform = ids[aid]
                if platform != "host" and not any(platform in r for r in refs):
                    problems.append(f"{slice_id}/{aid}: PASS needs a '{platform}' platform reference")
                for ref in refs:
                    ok, why = junit_testcase_passed(root, ref)
                    if not ok:
                        problems.append(f"{slice_id}/{aid}: {why}")
            if status == "PARTIAL" and not entry.get("notes"):
                problems.append(f"{slice_id}/{aid}: PARTIAL requires notes with the numbers")
        digest = summary.get("source_digest")
        if digest and slice_id == cur:
            actual = source_digest(root)
            if digest != actual:
                problems.append(f"{slice_id}: source_digest {digest[:12]} != tree {actual[:12]}")
    if problems:
        for p in problems:
            print(f"FAIL: {p}")
        return 1
    print(f"verify_evidence: OK (current slice: {cur or 'none'})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
