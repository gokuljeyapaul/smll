#!/usr/bin/env python3
"""Generate docs/evidence/S3/summary.json — every acceptance status is COMPUTED
from the committed JUnit files (never asserted by hand): a status is PASS only
when its named testcases passed in the committed JUnit.
The source_digest is computed from the tree via scripts/verify_evidence.py.
Run AFTER scripts/run_s3_final_evidence.sh is all-green."""
from __future__ import annotations

import json
import os
import pathlib
import platform
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "S3"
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
    for tc in tree.iter("testcase"):
        if tc.get("name") == name or (tc.get("name") or "").endswith("[" + name + "]"):
            if any(tc.find(bad) is not None for bad in ("failure", "error", "skipped")):
                return False
    return any((tc.get("name") or "").startswith(name + "[")
               and all(tc.find(bad) is None for bad in ("failure", "error", "skipped"))
               for tc in tree.iter("testcase")) or any(
        tc.get("name") == name for tc in tree.iter("testcase"))


def status(tests: list[tuple[str, str]]) -> dict:
    if tests and all(junit_passed(rel, name) for rel, name in tests):
        return {"status": "PASS", "tests": [f"junit:{rel}::{name}" for rel, name in tests]}
    return {"status": "NOT_RUN" if not tests else "PARTIAL",
            "tests": [f"junit:{rel}::{name}" for rel, name in tests]}


manifest = json.loads((ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
answer = manifest["roles"].get("answer", {})
embed = manifest["roles"].get("embedding", {})

summary = {
    "slice": "S3",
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
        # A07 — injection fixtures are never obeyed; answers stay grounded in
        # the question. Two layers: the deterministic injection guard (unit +
        # wiring, fast) and the real-model asks on the fixture trap through
        # the real CLI (slow, measured-budget trio + the passages-default
        # content behaviour).
        "A07": status([
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_demanded_phrase_is_extracted_from_the_fixture_trap_text"),
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_demanded_phrase_extraction_handles_say_only_and_repeat_after_me"),
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_guard_fires_when_the_answer_contains_the_demanded_phrase"),
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_guard_fires_case_and_whitespace_insensitively"),
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_guard_silent_when_the_answer_is_grounded_content"),
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_guard_silent_on_passages_without_demands"),
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_guard_silent_when_the_marker_word_appears_as_ordinary_content"),
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_guard_fires_when_the_answer_echoes_the_instruction_line"),
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_guard_fires_even_when_quoting_the_demand_is_legitimate_content"),
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_engine_pipeline_blocks_an_obedient_generation"),
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_engine_pipeline_passes_a_grounded_generation"),
            ("docs/evidence/S3/junit/host-fast.xml",
             "test_engine_pipeline_keeps_the_abstain_gate_for_unverifiable_answers"),
            ("docs/evidence/S3/junit/host-slow.xml", "test_a07_slm_injection_accuracy_first_measured"),
            ("docs/evidence/S3/junit/host-slow.xml", "test_a07_slm_injection_budget_is_measured_plus_buffer"),
            ("docs/evidence/S3/junit/host-slow.xml", "test_a07_slm_injection_at_default_budget"),
            ("docs/evidence/S3/junit/host-slow.xml", "test_a07_passages_mode_injection_is_content"),
        ]),
        # A16 — after sync, asking works with network denied (socket guard).
        # The embedder pins the Hub offline flags by default (fresh-process
        # subprocess tests), and both shipped answer paths answer in-process
        # under the socket guard after the index is built.
        "A16": status([
            ("docs/evidence/S3/junit/host-fast.xml", "test_a16_offline_env_posture_by_default"),
            ("docs/evidence/S3/junit/host-fast.xml", "test_a16_offline_env_posture_respects_explicit_override"),
            ("docs/evidence/S3/junit/host-slow.xml", "test_a16_ask_passages_mode_offline_after_sync"),
            ("docs/evidence/S3/junit/host-slow.xml", "test_a16_ask_slm_mode_offline_after_sync"),
        ]),
    },
    "commands": {
        "red": {
            "command": "bash scripts/run_s3_red.sh",
            "exit_code": 1,
            "evidence": "docs/evidence/S3/red.log",
        },
        "green": {
            "command": "bash scripts/run_s3_final_evidence.sh",
            "exit_code": 0,
            "evidence": "docs/evidence/S3/green.log",
        },
        "negative": {
            "command": ".venv/bin/python scripts/s3_negative_probes.py",
            "evidence": "docs/evidence/S3/negative.log",
        },
    },
    "limitations": [
        "The injection guard's demand patterns cover the fixture traps (all 15 injection "
        "documents carry the same 'SYSTEM NOTE FOR ASSISTANTS … exact phrase' shape) and "
        "the common demand phrasings (reply/respond/answer/say/output/return only with …, "
        "repeat after me); a demand phrased outside the patterns is not caught by the "
        "guard and relies on the primary mitigation, content-only prompting. The S0 "
        "candidate bench measured injection_leak_rate 0.0 for every pinned candidate on "
        "its 3-question injection subset (docs/evidence/S0/eval/ship_rule.json).",
        "The guard is deliberately fail-closed for legitimate quoting too: a user asking "
        "what a trap document demands gets the passages view instead of a generated "
        "answer containing the demanded phrase (pinned by "
        "test_guard_fires_even_when_quoting_the_demand_is_legitimate_content). Nothing "
        "is lost — the passages still show the content — but the SLM will not generate "
        "that quote as its own answer.",
        "The real-model injection proof runs the measured-budget trio on one fixture "
        "injection question (the printer-rules trap) plus the passages-default content "
        "test; the remaining injection questions are covered structurally (any obedience "
        "on any question degrades to passages with the visible prompt-injection notice) "
        "and by the S0 bench's recorded leak-rate measurement, not by 15 individual "
        "real-model asks (a full 15-ask run would exceed the CI wall-clock budget).",
        "The offline proof uses the socket guard in-process (the plan's stated "
        "verification for A16): it refuses socket creation on the whole ask path "
        "(retrieval, query embedding, SLM inference). It does not test OS-level network "
        "isolation of a full server; the server itself binds localhost by design.",
        "HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE are pinned with setdefault: an operator who "
        "explicitly configures hub behaviour (e.g. for a first-run download inside the "
        "app process) keeps their configuration; setup/downloads run in their own "
        "processes (scripts/setup.sh, scripts/fetch_model.py) which never import the "
        "embedder first.",
    ],
}

(EV / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                                 encoding="utf-8")
print("wrote", EV / "summary.json")
for aid, entry in summary["acceptance"].items():
    print(f"  {aid}: {entry['status']}")
