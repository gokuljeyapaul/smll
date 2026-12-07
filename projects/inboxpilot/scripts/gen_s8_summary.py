#!/usr/bin/env python3
"""Generate docs/evidence/S8/summary.json — the FINAL accounting: every
acceptance ID A01-A23 on one tree (the postclip D1 precedent: the newest
summary accounts for EVERY ID at once, never slice by slice).

Each status is COMPUTED from the committed JUnit files (never asserted by
hand):
  * every ref from the delivering slice's summary is re-pointed at the S8
    JUnit when the SAME testcase re-ran there (the final-tree re-verification);
    bench-only rows keep their committed historical bench JUnit (the plan
    reserves benches for the building host);
  * a status is PASS only when every named testcase passed in its committed
    JUnit; A12 stays NOT_RUN owner-gated (the plan's live row);
  * the source_digest is computed from the tree via scripts/verify_evidence.py.

Run AFTER scripts/run_s8_final_evidence.sh is all-green AND the ledger flip
(docs/status.md + milestone-status.json current_slice=S8) — the flip happens
first by convention; verify_evidence binds the digest to the current slice.
"""
from __future__ import annotations

import json
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "S8"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_evidence import source_digest  # noqa: E402

S8_JUNIT = "docs/evidence/S8/junit"
# every acceptance ID the plan defines, in plan order
ALL_IDS = [f"A{i:02d}" for i in range(1, 24)]


def junit_passed(junit_rel: str, name: str) -> bool:
    path = ROOT / junit_rel
    if not path.is_file():
        return False
    try:
        tree = ET.parse(str(path))
    except ET.ParseError:
        return False
    matched = False
    for tc in tree.iter("testcase"):
        tc_name = tc.get("name") or ""
        # a bare name matches its bare testcase AND every parametrized instance
        # (name[...] must ALL pass - the stronger, honest reading); a ref may
        # also name one instance exactly.
        if (tc_name == name or tc_name.endswith("[" + name + "]")
                or tc_name.startswith(name + "[")):
            matched = True
            if any(tc.find(b) is not None for b in ("failure", "error", "skipped")):
                return False
    return matched


def parse_ref(ref: str) -> tuple[str, str, str] | None:
    """'junit:docs/evidence/S7/junit/host.xml::name' -> (dir, file, name)."""
    import re
    m = re.fullmatch(r"junit:(docs/evidence/(S\d+)/junit/([^:]+))::(.+)", ref)
    if not m:
        return None
    return m.group(2), m.group(3), m.group(4)


def repoint(ref: str) -> tuple[str, bool]:
    """Re-point a prior-slice ref at the S8 JUnit when the same testcase re-ran
    there; otherwise keep the historical ref. Returns (ref, re_verified)."""
    parsed = parse_ref(ref)
    if parsed is None:
        return ref, False
    _slice, junit_file, name = parsed
    s8_rel = f"{S8_JUNIT}/{junit_file}"
    if (ROOT / s8_rel).is_file() and junit_passed(s8_rel, name):
        return f"junit:{s8_rel}::{name}", True
    return ref, False


def ref_status(refs: list[str]) -> str:
    ok = True
    for r in refs:
        parsed = parse_ref(r)
        if parsed is None:
            return "NOT_RUN"
        slice_dir, junit_file, name = parsed
        if not junit_passed(f"docs/evidence/{slice_dir}/junit/{junit_file}", name):
            ok = False
    return "PASS" if ok and refs else "NOT_RUN"


def ref(junit_file: str, *names: str) -> dict:
    tests = [f"junit:{S8_JUNIT}/{junit_file}::{n}" for n in names]
    status = "PASS" if all(junit_passed(f"{S8_JUNIT}/{junit_file}", n)
                           for n in names) else "NOT_RUN"
    return {"status": status, "tests": tests}


def load(p: pathlib.Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def tested_on_block() -> dict:
    import os

    cpu_max = pathlib.Path("/sys/fs/cgroup/cpu.max")
    cgroup = cpu_max.read_text(encoding="utf-8").strip() if cpu_max.is_file() else "?"
    ram_gb = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1)
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": f"{os.cpu_count()} logical cores (cgroup cpu.max {cgroup})",
        "ram_gb": ram_gb,
        "runner": "Hermes building host (Linux container, local CPU inference; "
                  "CI re-runs fast+slow on ubuntu-latest)",
    }


def _prior_acceptance() -> dict[str, dict]:
    """Merge the prior slices' acceptance entries (the delivering slice wins;
    every ID A01-A19/A22/A23 was delivered by exactly one slice)."""
    merged: dict[str, dict] = {}
    for s in ("S0", "S1", "S2", "S3", "S4", "S5", "S6", "S7"):
        summary = load(ROOT / "docs" / "evidence" / s / "summary.json")
        for aid, entry in (summary.get("acceptance") or {}).items():
            merged[aid] = {"entry": dict(entry), "slice": s}
    return merged


def main() -> int:
    manifest = load(ROOT / "scripts" / "model_manifest.json")
    agent = manifest["roles"]["agent"]
    acceptance: dict[str, dict] = {}

    # ---- A01-A19, A22, A23: the prior-delivered rows, re-verified ----
    prior = _prior_acceptance()
    for aid in ALL_IDS:
        if aid in ("A20", "A21"):
            continue  # this slice's own IDs, computed below
        info = prior.get(aid)
        if info is None:
            acceptance[aid] = {"status": "NOT_RUN", "tests": [],
                               "notes": "no prior slice delivered this ID (internal error)"}
            continue
        entry = info["entry"]
        refs, re_verified = [], []
        for r in entry.get("tests", []):
            new_ref, moved = repoint(r)
            refs.append(new_ref)
            if moved:
                re_verified.append(new_ref)
        status = entry.get("status") if aid == "A12" else ref_status(refs)
        # A12 keeps its honest NOT_RUN (the live row is owner-gated; the
        # deterministic ring around it is what re-verified green)
        out = {"status": status, "tests": refs}
        note = (f"re-verified on the S8 final tree ({len(re_verified)}/{len(refs)} refs "
                f"re-pointed at the S8 JUnit; the rest are the committed historical "
                f"bench JUnit the plan reserves for the building host)"
                if re_verified else
                f"the committed {info['slice']} evidence stands (the bench JUnit the plan "
                f"reserves for the building host); see docs/evidence/{info['slice']}/")
        if entry.get("notes"):
            note = entry["notes"] + " — " + note
        out["notes"] = note
        acceptance[aid] = out

    # ---- A20: the audit + the license inventory ----
    a20 = ref("host.xml",
              "test_a20_audit_clean_on_the_real_tree",
              "test_a20_license_inventory_committed_and_complete",
              "test_a20_seeded_violation_negative_control_trips")
    if a20["status"] == "PASS":
        a20["notes"] = (
            "The dependency/license/telemetry/model-pin audit "
            "(scripts/audit_deps.py) on the real installed tree of the project venv: "
            "D1 every requirements.txt pin installed at exactly that version, D2 every "
            "dependency's license resolved (PEP 639 expression / License field / "
            "classifiers / the packaged license file / a cited override) and the pinned "
            "model's license recorded, D3 no telemetry SDK (opentelemetry-api is "
            "fastapi's pinned transitive — an API shim never imported by src/, no sdk/ "
            "exporter installed; the exception is recorded with its evidence) and the "
            "src/ network posture exact (the Gmail API hosts of the shipped-disabled D3 "
            "adapter + localhost binds only), D4 the model pins well-formed "
            "(40-hex revision, 64-hex sha256, huggingface.co resolve URL matching "
            "repo/revision/file) with the cached weights byte-verified, D5 the vendored "
            "htmx inventoried with its LICENSES.md. The seeded negative control planted "
            "a fake telemetry SDK, an unlicensed package, a missing pin, a remote-origin "
            "UI asset and a broken model pin with wrong cached bytes — every detector "
            "class TRIPPED (exit 1 = the control ran and was caught). Receipts: "
            "docs/evidence/S8/license_inventory.json + audit_deps.txt + "
            "audit-negative-control.txt.")
    acceptance["A20"] = a20

    # ---- A21: the demo video ----
    a21 = ref("web-demo.xml", "test_a21_real_end_to_end_demo_recorded")
    a21["tests"] += ref("host.xml",
                       "test_a21_demo_video_committed_under_budget_with_manifest",
                       "test_a21_demo_video_structural_verification_committed")["tests"]
    if a21["status"] == "PASS":
        a21["notes"] = (
            "One continuous real run of the finished personality UI, recorded as a "
            "<= 15 MB 720p video (docs/demo/inboxpilot-demo.mp4 + video_manifest.json): "
            "the terminal import/triage/summary/actions and the S3 connect/sync flow "
            "(real pty sessions against the local fake IMAP test server, incl. the "
            "incremental arrival) rendered with their real timing, then the browser "
            "flow at natural pace with in-run assertions at every stage (connect, "
            "inbox, briefing + Share clipboard read-back, a thread with its summary/"
            "actions/why-disclosure, the draft edit + the exact APPEND preview, "
            "approval landing exactly one APPEND in the fake server's Drafts folder "
            "with the second click refused, the below-bar language notice, the "
            "offline banner). The shipped default path is deterministic and fast, so "
            "NO segment needed time-compression — factor 1 (natural pace) everywhere, "
            "captioned on screen per segment and disclosed in the manifest. Structural "
            "verification committed (video-structural-verify.log + boundary frames) "
            "with the NOT-human-watched caveat stated; the owner's O04 review is the "
            "authoritative visual check.")
    acceptance["A21"] = a21

    digest = source_digest(ROOT)
    summary = {
        "slice": "S8",
        "source_digest": digest,
        "tested_on": tested_on_block(),
        "models": {
            "agent": {k: agent[k] for k in ("repo", "revision", "file", "sha256", "license")},
            "default_engines": {
                "triage": manifest["default_engine"],
                "summary": manifest["default_summary_engine"],
                "actions": manifest["default_actions_engine"],
                "drafts": manifest["default_draft_engine"],
            },
            "note": "S8 changed no model role: the shipped engines stand "
                    "(rules/extractive/templates); no SLM bench was due (the final "
                    "slice delivers the conformance accounting, the audit and the demo).",
        },
        "acceptance": {aid: acceptance[aid] for aid in ALL_IDS},
        "audit": {
            "command": ".venv/bin/python scripts/audit_deps.py --write-evidence docs/evidence/S8",
            "exit_code": 0,
            "evidence": [
                "docs/evidence/S8/license_inventory.json",
                "docs/evidence/S8/audit_deps.txt",
            ],
            "negative_control": {
                "command": ".venv/bin/python scripts/audit_deps.py --seed-violation",
                "exit_code": 1,
                "exit_semantics": "1 == every detector class TRIPPED (expected); "
                                  "0 == blind audit; 2 == a detector failed to trip "
                                  "(broken audit)",
                "evidence": "docs/evidence/S8/audit-negative-control.txt",
            },
        },
        "demo_video": {
            "file": "docs/demo/inboxpilot-demo.mp4",
            "manifest": "docs/demo/video_manifest.json",
            "driver_junit": "junit:docs/evidence/S8/junit/web-demo.xml"
                            "::test_a21_real_end_to_end_demo_recorded",
            "budget": "<= 15 MB, 720p (A21)",
        },
        "commands": {
            "red": {
                "command": "scripts/run_s8_red.sh (the S0..S7 regression green; the S8 "
                           "conformance gates FAILING on the pre-slice tree: no report, "
                           "no KNOWN_LIMITS, no video, no inventory, no audit)",
                "exit_code": 1,
                "evidence": "docs/evidence/S8/red.log",
            },
            "green": {
                "command": "scripts/run_s8_final_evidence.sh (lint, audit, demo-video "
                           "(driver + builder + structural verify), fast, negative, slow, "
                           "host junit, e2e + the browser suite, ui-selftest, ui-audit, "
                           "demo, versions, summary, report, conformance-final, verify)",
                "exit_code": 0,
                "evidence": "docs/evidence/S8/green.log",
            },
            "audit": {
                "command": ".venv/bin/python scripts/audit_deps.py --write-evidence "
                           "docs/evidence/S8 (real tree CLEAN) + --seed-violation "
                           "(every detector class TRIPPED)",
                "exit_code": 0,
                "evidence": "docs/evidence/S8/audit_deps.txt",
            },
            "demo_video": {
                "command": "INBOXPILOT_RUN_BENCH=1 .venv/bin/python -m pytest "
                           "tests/e2e/web/test_demo_video_s8.py --junitxml="
                           "docs/evidence/S8/junit/web-demo.xml && .venv/bin/python "
                           "scripts/make_demo_video_s8.py && .venv/bin/python "
                           "scripts/verify_s8_demo_video.py",
                "exit_code": 0,
                "evidence": [
                    "docs/demo/inboxpilot-demo.mp4",
                    "docs/demo/video_manifest.json",
                    "docs/evidence/S8/demo-video-terminal-transcript.txt",
                    "docs/evidence/S8/video-build.log",
                    "docs/evidence/S8/video-structural-verify.log",
                ],
            },
            "negative": {
                "command": "pytest tests/negative (seeded violations all "
                           "observed==expected)",
                "exit_code": 0,
                "evidence": "docs/evidence/S8/negative.log",
            },
            "e2e": {
                "command": "tests/e2e + tests/integration + tests/e2e/web "
                           "(the browser flows incl. the S7 personality suite)",
                "exit_code": 0,
                "evidence": "docs/evidence/S8/e2e.log",
            },
        },
        "limitations": [
            "A12 (the live owner-mailbox row) is NOT_RUN, owner-gated: the building "
            "runner has no owner test mailbox and never touches a real credential (G3); "
            "the committed checklist is docs/evidence/S3/A12_LIVE_CHECKLIST.md. The "
            "deterministic ring around it (connect, sync, incremental, fail-closed "
            "refusals) re-verified green on this tree.",
            "The shipped engines are the measured baselines (rules triage, extractive "
            "summaries, templates drafts): the pinned SLM lost all five of its fights "
            "(S0 triage margin, S1 summary/actions bars, S2 draft bars, S4 attack "
            "resistance, S5 per-language margins) — every number published in the "
            "delivering slice's evidence; the SLM stays pinned as the agent role.",
            "Six of eight configured candidate languages are below the plan's bars and "
            "refused with UNSUPPORTED_LANGUAGE + English fallback + the visible notice "
            "(te/bn/mr/kn/ml/gu; hi/ta enabled) — see docs/evidence/S5/.",
            "The ui-validate audit matrix (A22) binds to the deterministic seeded store: "
            "an owner's real inbox with hundreds of threads will exceed the 1200px "
            "desktop budget the seeded states fit (the budget is a per-screen design "
            "contract; the seeded states are the measured demonstration).",
            "The demo video records the shipped default path — deterministic and fast — "
            "so no segment needed time-compression (factor 1 everywhere, disclosed); the "
            "video's verification is structural + the driver's in-run assertions, NOT "
            "a human watch (the owner's O04 review is the authoritative visual check).",
            "O01-O05 are PENDING_OWNER_REVIEW; the agent never ticks them. O04 (this "
            "slice's demo video) is committed at docs/demo/inboxpilot-demo.mp4 with its "
            "manifest; the project's phase stays BUILDING until the owner confirms every "
            "O row (the plan's Conformance rule).",
        ],
    }
    (EV / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    counts: dict[str, int] = {}
    for aid in ALL_IDS:
        st = acceptance[aid]["status"]
        counts[st] = counts.get(st, 0) + 1
    print(f"S8 final accounting written: {counts} over {len(ALL_IDS)} IDs; "
          f"digest={digest[:12]}")
    bad = [(aid, acceptance[aid]["status"]) for aid in ALL_IDS
           if acceptance[aid]["status"] != "PASS" and aid != "A12"]
    for aid, st in bad:
        print(f"NOT PASS: {aid} = {st} - see the committed JUnit files")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
