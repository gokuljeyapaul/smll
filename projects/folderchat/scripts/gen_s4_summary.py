#!/usr/bin/env python3
"""Generate docs/evidence/S4/summary.json — every acceptance status is COMPUTED
from the committed JUnit files (never asserted by hand): a status is PASS only
when its named testcases passed in the committed JUnit.
The source_digest is computed from the tree via scripts/verify_evidence.py.
Run AFTER scripts/run_s4_final_evidence.sh is all-green."""
from __future__ import annotations

import json
import os
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "S4"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_evidence import source_digest  # noqa: E402


def _cpu_desc() -> str:
    quota = "?"
    try:
        quota = pathlib.Path("/sys/fs/cgroup/cpu.max").read_text().strip()
    except OSError:
        pass
    return f"{os.cpu_count() or '?'} visible cores; cgroup cpu.max {quota} (co-tenant load)"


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
        if tc_name == name or tc_name.startswith(name + "["):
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

# The measured per-language verdicts are data: the A17 test list includes the
# enabled-language flow tests only when the measured eval actually enabled the
# language (an honest list — nothing is claimed that the measurement did not).
import yaml  # noqa: E402

lang_config = yaml.safe_load((ROOT / "config" / "languages.yaml").read_text(encoding="utf-8"))
es_enabled = bool(lang_config["languages"]["es"]["enabled"])

a17_tests: list[tuple[str, str]] = [
    # the config is data, validated by a schema; enablement requires a recorded
    # passing eval; detection identifies every fixture question's language
    ("docs/evidence/S4/junit/host-fast.xml", "test_config_carries_the_language_schema"),
    ("docs/evidence/S4/junit/host-fast.xml", "test_enabled_language_has_passed_its_eval"),
    ("docs/evidence/S4/junit/host-fast.xml", "test_enabled_without_pass_is_refused_at_startup"),
    ("docs/evidence/S4/junit/host-fast.xml", "test_enabled_with_missing_evidence_is_refused_at_startup"),
    ("docs/evidence/S4/junit/host-fast.xml", "test_malformed_language_entry_is_refused_at_startup"),
    ("docs/evidence/S4/junit/host-fast.xml", "test_default_language_must_be_enabled"),
    ("docs/evidence/S4/junit/host-fast.xml", "test_detection_identifies_every_fixture_question_language"),
    ("docs/evidence/S4/junit/host-fast.xml", "test_detection_falls_back_to_the_default_language_when_inconclusive"),
    ("docs/evidence/S4/junit/host-fast.xml", "test_gate_supports_enabled_languages_without_notice"),
    ("docs/evidence/S4/junit/host-fast.xml", "test_gate_refuses_a_configured_but_failing_language"),
    # the committed per-language evals: bars, verdicts, wiring, measured SLM
    ("docs/evidence/S4/junit/host-fast.xml", "test_committed_evals_back_every_configured_language"),
    ("docs/evidence/S4/junit/host-fast.xml", "test_slm_language_capability_is_measured_not_assumed"),
    ("docs/evidence/S4/junit/host-fast.xml", "test_supported_languages_pass_their_evals_and_are_answered"),
    # the end-to-end gate on the real index (CLI + the web UI's SSE stream)
    ("docs/evidence/S4/junit/host-slow.xml", "test_a17_unsupported_language_gets_notice_and_keyword_results"),
    ("docs/evidence/S4/junit/host-slow.xml", "test_a17_slm_mode_is_never_silently_attempted_for_unsupported"),
    ("docs/evidence/S4/junit/host-slow.xml", "test_languages_subcommand_lists_the_configured_languages"),
    ("docs/evidence/S4/junit/host-slow.xml", "test_a17_sse_unsupported_language_notice_and_passages"),
]
if es_enabled:
    a17_tests += [
        ("docs/evidence/S4/junit/host-slow.xml", "test_a17_enabled_language_answered_in_that_language"),
        ("docs/evidence/S4/junit/host-slow.xml", "test_a17_sse_enabled_language_answered_without_notice"),
    ]

slm_note = {}
for code in sorted(lang_config["languages"]):
    ev_path = ROOT / lang_config["languages"][code]["eval"]["evidence"]
    if ev_path.is_file():
        doc = json.loads(ev_path.read_text(encoding="utf-8"))
        slm_note[code] = {
            "verdict": doc["verdict"],
            "recall_at_8": doc["retrieval"]["recall_at_k"],
            "answer_span_surfacing": doc["answer"]["surfacing_rate"],
            "slm_answer_f1": doc.get("slm", {}).get("answer_f1"),
            "slm_ship_rule_pass": doc.get("slm", {}).get("ship_rule_pass"),
        }

summary = {
    "slice": "S4",
    "source_digest": source_digest(ROOT),
    "tested_on": {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": _cpu_desc(),
        "ram_gb": round(_ram_gb(), 1),
        "runner": "Hermes building host (Linux container, local CPU inference); "
                  "CI re-runs fast+slow on the pinned runner",
    },
    "models": {
        "answer": {
            "repo": answer.get("repo", ""), "revision": answer.get("revision", ""),
            "file": answer.get("file", ""), "sha256": answer.get("sha256", ""),
            "license": answer.get("license", ""),
        },
        "embedding": {
            "repo": embed.get("repo", ""), "revision": embed.get("revision", ""),
            "file": embed.get("file", ""), "sha256": embed.get("sha256", ""),
            "license": embed.get("license", ""),
        },
    },
    "acceptance": {
        # A17 — languages configurable within the model's limits: an enabled
        # language has passed its per-language eval (retrieval recall@8 >= 0.90,
        # shipped-answer gold-span surfacing >= 0.80 — both measured with the
        # real pinned components on that language's own synthetic fixtures);
        # a configured-but-failing language is answered with a clear
        # UNSUPPORTED_LANGUAGE notice and keyword results, and the pinned model
        # is never silently attempted for it. The SLM's own per-language
        # capability is measured (small recorded subsets, raw captures
        # committed) and published whatever the numbers are.
        "A17": status(a17_tests),
    },
    "measured_languages": slm_note,
    "commands": {
        "red": {
            "command": "bash scripts/run_s4_red.sh",
            "exit_code": 1,
            "evidence": "docs/evidence/S4/red.log",
        },
        "green": {
            "command": "bash scripts/run_s4_final_evidence.sh",
            "exit_code": 0,
            "evidence": "docs/evidence/S4/green.log",
        },
        "language_eval": {
            "command": ".venv/bin/python scripts/run_s4_language_eval.py",
            "evidence": "docs/evidence/S4/eval/",
        },
        "negative": {
            "command": ".venv/bin/python scripts/s4_negative_probes.py",
            "evidence": "docs/evidence/S4/negative.log",
        },
    },
    "limitations": [
        "Language detection is deterministic over the CONFIGURED languages only "
        "(script + configured function words, src/folderchat/langs.py): a question in an "
        "unconfigured language either falls to the configured default or is detected as "
        "its closest configured relative (e.g. a French question may score enough Spanish "
        "function words to be detected as Spanish). Either way it never gets a generated "
        "answer the build has not measured — enabled languages answer, everything else "
        "gets keyword results — but the notice names the detected configured language, "
        "not the user's actual language.",
        "A question with too little signal (fewer than 3 word tokens, or no letters) "
        "falls back to the configured default language and is answered there; the "
        "detector never refuses a terse English question, at the cost of not being able "
        "to flag terse questions in other languages.",
        "Each per-language eval indexes ONLY that language's synthetic corpus (the "
        "language is measured in isolation); a mixed-language index is the real-world "
        "case and is exercised by the e2e tests and the demo, not by the eval bars.",
        "The per-language SLM measurement (the 'slm' block in each eval JSON) is a small "
        "fixed subset (3-4 answerable + 1 unanswerable questions per language, ids "
        "recorded, raw per-question captures committed) run at the product budget — it "
        "discloses the pinned model's measured capability per language, not a full "
        "per-language bench; the S0 full-set English measurement stands as the English "
        "record (docs/evidence/S0/eval/).",
        "CJK text has no BM25 keywords in this stack (the term regex and SQLite FTS5's "
        "unicode61 tokenizer yield no word tokens for Japanese), so keyword results for "
        "CJK-script questions come from the vector side (the pinned multilingual-e5 "
        "embedder) — and the extractive key-sentence answer path cannot surface gold "
        "spans without term overlap, which is the measured reason Japanese fails its "
        "answer eval (see docs/evidence/S4/eval/ja.json). Proper CJK word segmentation "
        "is future work.",
        "The per-language eval re-verification (scripts/run_s4_language_eval.py --verify) "
        "recomputes retrieval+answer verdicts on the final tree but not the SLM subsets "
        "(real asks are non-deterministic in latency and degenerate output; their raw "
        "captures are the committed evidence).",
    ],
}

(EV / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                                 encoding="utf-8")
print("wrote", EV / "summary.json")
for aid, entry in summary["acceptance"].items():
    print(f"  {aid}: {entry['status']}")
print("measured languages:", json.dumps(slm_note, indent=1))
