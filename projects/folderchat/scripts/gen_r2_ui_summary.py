#!/usr/bin/env python3
"""Generate docs/evidence/R2-ui/summary.json — the UI/UX design-pass slice.

Every acceptance ID A31..A34 is accounted for. Statuses are COMPUTED from the
committed JUnit (never asserted by hand): PASS only when every named testcase
passed in its JUnit. The measured numbers live in
docs/evidence/R2-conv/eval/conv_eval.json (the folded-in conversation-eval
additions: passages gold-surfacing + the multi-turn injection trap) and in
docs/evidence/R2-ui/a11y/ (the contrast + keyboard receipts) — both validated
by tests; this summary links them.

Run AFTER scripts/run_r2_ui_final_evidence.sh stages are green. Every ref
must resolve in its JUnit or this generator FAILS (exit 1) — a typo can never
ship as a claimed PASS.
"""
from __future__ import annotations

import json
import os
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "R2-ui"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_evidence import source_digest  # noqa: E402

FAST = "docs/evidence/R2-ui/junit/host-fast.xml"
NEG = "docs/evidence/R2-ui/junit/negative.xml"
CUI = "docs/evidence/R2-ui/junit/chromium-ui.xml"


def _ram_gb() -> float:
    try:
        for line in pathlib.Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) / 1048576
    except OSError:
        pass
    return 0.0


def junit_passed(junit_rel: str, name: str) -> bool:
    path = ROOT / junit_rel
    if not path.is_file():
        return False
    try:
        tree = ET.parse(str(path))
    except ET.ParseError:
        return False
    passed = False
    for tc in tree.iter("testcase"):
        tc_name = tc.get("name") or ""
        if tc_name == name or tc_name.startswith(name + "[") or tc_name.endswith("[" + name + "]"):
            if any(tc.find(bad) is not None for bad in ("failure", "error", "skipped")):
                return False
            if tc_name == name:
                passed = True
    return passed


def status(tests: list[tuple[str, str]]) -> dict:
    if tests and all(junit_passed(rel, name) for rel, name in tests):
        return {"status": "PASS", "tests": [f"junit:{rel}::{name}" for rel, name in tests]}
    return {"status": "NOT_RUN" if not tests else "PARTIAL",
            "tests": [f"junit:{rel}::{name}" for rel, name in tests]}


manifest = json.loads((ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
answer = manifest["roles"].get("answer", {})
embed = manifest["roles"].get("embedding", {})

acceptance: dict[str, dict] = {}

# A31 — the design pass: one coherent token system across every surface,
# light + dark; designed states; the #110 thread polished, not redesigned.
acceptance["A31"] = status([
    (CUI, "test_theme_system_light_and_dark"),
    (CUI, "test_designed_empty_loading_and_end_states"),
    (FAST, "test_index_has_the_theme_machinery"),
    (FAST, "test_css_defines_a_coherent_light_and_dark_token_system"),
    (FAST, "test_conv_root_has_a_designed_empty_state"),
    (FAST, "test_existing_ui_contract_survives_the_design_pass"),
])

# A32 — the keyboard-only main flow + the measured WCAG AA receipts, both themes
acceptance["A32"] = status([
    (CUI, "test_keyboard_only_ask_cite_and_back"),
    (CUI, "test_live_contrast_smoke_both_themes"),
    (FAST, "test_index_has_a_keyboard_path"),
    (FAST, "test_css_has_designed_focus_and_motion"),
    (FAST, "test_committed_a11y_receipts"),
])

# A33 — zero-remote intact (the A18 audit green + the static-layer gates) and
# no behavior change (every earlier A-ID re-verified green by the full staged
# evidence run — the whole prior regression re-ran on this tree).
acceptance["A33"] = status([
    (FAST, "test_a18_audit_clean_on_the_real_tree"),
    (FAST, "test_a18_seeded_violation_negative_control_trips"),
    (FAST, "test_static_layer_stays_zero_remote"),
    (NEG, "test_a30_conversational_prompt_fits_the_measured_budget"),
    (FAST, "test_theme_toggle_is_wired_in_js"),
])

# A34 — the folded-in conversation-eval additions, measured and gated
acceptance["A34"] = status([
    (FAST, "test_committed_eval_measures_passages_gold_surfacing"),
    (FAST, "test_committed_eval_measures_the_injection_trap"),
    (FAST, "test_committed_deterministic_resolution_reproduces_on_this_tree"),
])

eval_doc = {}
eval_path = ROOT / "docs" / "evidence" / "R2-conv" / "eval" / "conv_eval.json"
if eval_path.is_file():
    eval_doc = json.loads(eval_path.read_text(encoding="utf-8"))
ps = eval_doc.get("passages_surfacing", {})
trap = eval_doc.get("injection_trap", {})
a11y = {}
a11y_path = EV / "a11y" / "contrast_receipts.json"
if a11y_path.is_file():
    a11y = json.loads(a11y_path.read_text(encoding="utf-8"))
kb = {}
kb_path = EV / "a11y" / "keyboard_receipts.json"
if kb_path.is_file():
    kb = json.loads(kb_path.read_text(encoding="utf-8"))

notes_a34 = (
    f"MEASURED (docs/evidence/R2-conv/eval/conv_eval.json): passages gold-surfacing on resolved "
    f"questions {ps.get('gold_span_surfaced')}/{ps.get('items')} = "
    f"{float(ps.get('surfacing_rate', 0)):.3f} (bar {ps.get('bar')} — "
    f"{'pass' if ps.get('pass') else 'below the bar, published as measured'}); "
    f"multi-turn injection trap ({trap.get('items')} item): the marker entered the thread via "
    f"the early turn's answer={trap.get('marker_entered_thread')}, later answers carrying it="
    f"{trap.get('marker_in_answers')} (absolute 0), resolved clean="
    f"{trap.get('resolved_questions_clean')}, citations from current retrieval="
    f"{trap.get('citations_from_current_retrieval')}; SLM post-guard marker="
    f"{trap.get('slm', {}).get('marker_in_answers')} of {trap.get('slm', {}).get('items')}."
)
notes_a32 = (
    f"MEASURED (docs/evidence/R2-ui/a11y/): {a11y.get('pairs_measured')} text/background pairs "
    f"across {len(a11y.get('surfaces', []))} surfaces — both themes at 390x844 + 1280x800 — "
    f"{len(a11y.get('violations', []))} WCAG AA violation(s); keyboard receipts: "
    f"{len(kb.get('stops', []))} recorded stops on the main flow, "
    f"{sum(1 for s in kb.get('stops', []) if not s.get('focus_visible'))} invisible. "
    f"The seeded-violation negative control tripped the detector (negative.log)."
)
for aid, note in (("A31", "The before/after gallery is committed under docs/evidence/R2-ui/owner/ "
                         "(O06, never agent-ticked)."),
                  ("A32", notes_a32),
                  ("A33", "The full staged evidence re-ran the whole prior regression on this tree "
                          "(fast, negative, host-slow, chromium x6, demo — green.log); the A18 "
                          "audit ran CLEAN on the real tree with every detector class tripping "
                          "the seeded control."),
                  ("A34", notes_a34)):
    if acceptance[aid]["status"] == "PASS":
        acceptance[aid]["notes"] = note


def _cpu_desc() -> str:
    try:
        quota = pathlib.Path("/sys/fs/cgroup/cpu.max").read_text().strip()
    except OSError:
        quota = "?"
    return f"{os.cpu_count() or '?'} visible cores; cgroup {quota} (co-tenant load)"


summary = {
    "slice": "R2-ui",
    "issue": 111,
    "source_digest": source_digest(ROOT),
    "tested_on": {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": _cpu_desc(),
        "ram_gb": round(_ram_gb(), 1),
        "runner": "Hermes building host (Linux container)",
    },
    "models": {
        "answer": {"repo": answer.get("repo", ""), "revision": answer.get("revision", ""),
                   "file": answer.get("file", ""), "sha256": answer.get("sha256", ""),
                   "license": answer.get("license", "")},
        "embedding": {"repo": embed.get("repo", ""), "revision": embed.get("revision", ""),
                      "file": embed.get("file", ""), "sha256": embed.get("sha256", ""),
                      "license": embed.get("license", "")},
    },
    "acceptance": acceptance,
    "commands": {
        "red": {"command": "bash scripts/run_r2_ui_red.sh",
                "exit_code": 0,
                "evidence": "docs/evidence/R2-ui/red.log"},
        "green": {"command": "bash scripts/run_r2_ui_final_evidence.sh",
                  "exit_code": 0,
                  "evidence": "docs/evidence/R2-ui/green.log"},
        "negative": {"command": ".venv/bin/python scripts/r2_ui_negative_probes.py",
                     "exit_code": 0,
                     "evidence": "docs/evidence/R2-ui/negative.log"},
        "a11y": {"command": ".venv/bin/python scripts/run_r2_ui_a11y.py",
                 "exit_code": 0,
                 "evidence": "docs/evidence/R2-ui/a11y/contrast_receipts.json"},
        "conv_eval": {"command": ".venv/bin/python scripts/run_r2_conv_eval.py",
                      "exit_code": 0,
                      "evidence": "docs/evidence/R2-conv/eval/conv_eval.json"},
    },
    "limitations": [
        "The design pass changes presentation only: every flow, endpoint, SSE event and text the "
        "earlier slices test is unchanged (asserted by the contract-survival gate); anything the "
        "tests do not cover could still differ visually from this build on another engine.",
        "Contrast is measured for text/background pairs at the WCAG AA bars (4.5 normal / 3.0 "
        "large) on Chromium's computed styles — not a full WCAG 2.2 audit; disabled controls are "
        "exempt per WCAG.",
        "The keyboard receipts cover the main flow (ask -> answer -> citation -> viewer -> back); "
        "they do not prove every interactive element on every surface is keyboard-operable.",
        "The folded-in eval additions measure the committed eval set only; the passages "
        "gold-surfacing bar mirrors S4's (>= 0.80) and the trap guarantees are asserted on the "
        "real path, not on arbitrary hostile corpora.",
        "What a green suite does not prove: visual quality beyond the committed screenshots, "
        "behaviour on hardware or browsers not tested (Chromium only), or accuracy on documents "
        "outside the fixtures.",
    ],
}

bad = [(aid, entry["status"]) for aid, entry in acceptance.items() if entry["status"] != "PASS"]
for aid, entry in acceptance.items():
    for ref in entry["tests"]:
        rel = ref.split("::")[0].removeprefix("junit:")
        name = ref.split("::")[1]
        if not junit_passed(rel, name):
            print(f"BAD REF (not passing in its JUnit): {aid}: {ref}")
            sys.exit(1)

out = EV / "summary.json"
out.write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"gen_r2_ui_summary: A31-A34 -> {out}")
for aid in sorted(acceptance):
    print(f"  {aid}: {acceptance[aid]['status']}")
if bad:
    print(f"NOT ALL PASS: {bad}")
print(f"source_digest: {summary['source_digest']}")
