#!/usr/bin/env python3
"""Generate docs/evidence/R2-conv/summary.json — the conversation-mode slice.

Every acceptance ID A27..A30 is accounted for. Statuses are COMPUTED from the
committed JUnit (never asserted by hand): PASS only when every named testcase
passed in its JUnit. The measured numbers (follow-up resolution accuracy, the
SLM-assisted rewrite, the SLM's conversational answering, the bounded window)
live in docs/evidence/R2-conv/eval/conv_eval.json and are validated by
tests/unit/test_conv_eval_evidence.py — this summary links them.

Run AFTER scripts/run_r2_conv_final_evidence.sh stages are green. Every ref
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
EV = ROOT / "docs" / "evidence" / "R2-conv"
sys.path.insert(0, str(ROOT / "scripts"))
from verify_evidence import source_digest  # noqa: E402

FAST = "docs/evidence/R2-conv/junit/host-fast.xml"
SLOW = "docs/evidence/R2-conv/junit/host-slow.xml"
NEG = "docs/evidence/R2-conv/junit/negative.xml"
CCONV = "docs/evidence/R2-conv/junit/chromium-conv.xml"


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

# A27 — follow-up resolution BEFORE retrieval, both modes; measured on the eval set
acceptance["A27"] = status([
    (FAST, "test_resolver_reproduces_the_committed_eval_contract_exactly"),
    (FAST, "test_resolver_resolves_pronoun_ellipsis_and_relative_time"),
    (FAST, "test_resolver_marks_passthrough_for_standalone_and_context_free"),
    (FAST, "test_resolver_uses_only_user_turns_never_assistant_or_document_text"),
    (FAST, "test_resolver_resolution_is_chained_via_stored_standalone_forms"),
    (FAST, "test_conv_limits_exist_in_range_and_out_of_range_refused"),
    (FAST, "test_conversation_config_slm_rewrite_ship_rule_gate"),
    (FAST, "test_committed_deterministic_resolution_reproduces_on_this_tree"),
    (FAST, "test_committed_eval_publishes_slm_numbers_whatever_they_are"),
    (FAST, "test_committed_ship_rule_agrees_with_its_own_numbers"),
    (SLOW, "test_followup_resolves_before_retrieval_in_both_modes"),
    (SLOW, "test_ask_starts_a_conversation_and_completes_a_turn"),
])

# A28 — chat-style thread UI over the existing ask flow (SSE + citations stay)
acceptance["A28"] = status([
    (CCONV, "test_a28_thread_two_turns_resolve_cite_and_open_source"),
    (CCONV, "test_a28_refresh_restores_thread_and_end_wipes"),
    (SLOW, "test_refresh_restores_the_thread_from_the_spool"),
    (SLOW, "test_ask_starts_a_conversation_and_completes_a_turn"),
])

# A29 — the wipe negative-proven (end / reset / shutdown / TTL + seeded residue)
acceptance["A29"] = status([
    (FAST, "test_store_lifecycle_spools_then_end_wipes_every_trace"),
    (FAST, "test_store_ttl_sweep_wipes_idle_sessions_and_seeded_residue"),
    (FAST, "test_store_wipe_all_clears_memory_and_spool"),
    (FAST, "test_store_evicts_oldest_session_beyond_the_cap"),
    (FAST, "test_store_append_is_idempotent_per_nonce"),
    (SLOW, "test_end_conversation_wipes_memory_and_spool"),
    (SLOW, "test_clear_all_data_wipes_conversation_sessions"),
    (SLOW, "test_cli_reset_leaves_no_session_spool_behind"),
    (SLOW, "test_server_shutdown_wipes_every_session_spool"),
    (SLOW, "test_abandoned_session_expires_via_ttl_sweeper"),
    (SLOW, "test_live_session_survives_within_ttl_control"),
])

# A30 — bounded conversation window within the measured token budget
acceptance["A30"] = status([
    (NEG, "test_a30_conversational_prompt_fits_the_measured_budget"),
    (NEG, "test_a30_window_drops_oldest_turns_first_and_keeps_the_question"),
    (FAST, "test_committed_eval_records_the_bounded_window_measurement"),
    (FAST, "test_store_caps_turn_text_and_bounded_window"),
])

eval_doc = {}
eval_path = EV / "eval" / "conv_eval.json"
if eval_path.is_file():
    eval_doc = json.loads(eval_path.read_text(encoding="utf-8"))

det_acc = float(eval_doc.get("deterministic", {}).get("accuracy", 0.0))
slm_rw = float(eval_doc.get("slm_rewrite", {}).get("accuracy", 0.0))
rc = eval_doc.get("retrieval_contrast", {})
notes_common = (
    f"MEASURED (docs/evidence/R2-conv/eval/conv_eval.json): deterministic resolution exact-match "
    f"accuracy {det_acc:.3f}; SLM-assisted rewrite accuracy {slm_rw:.3f} on the same set — "
    f"{eval_doc.get('ship_rule', {}).get('verdict', 'ship rule not recorded')}; "
    f"gold-file recall@8 raw follow-up {float(rc.get('raw_recall_at_8', 0)):.3f} vs resolved "
    f"{float(rc.get('resolved_recall_at_8', 0)):.3f} (context-decisive: "
    f"{rc.get('context_decisive', [])})."
)

for aid, extra in (("A27", ""), ("A28", ""), ("A29", ""), ("A30", "")):
    if acceptance[aid]["status"] == "PASS":
        acceptance[aid]["notes"] = notes_common + extra

def _cpu_desc() -> str:
    try:
        quota = pathlib.Path("/sys/fs/cgroup/cpu.max").read_text().strip()
    except OSError:
        quota = "?"
    return f"{os.cpu_count() or '?'} visible cores; cgroup {quota} (co-tenant load)"


summary = {
    "slice": "R2-conv",
    "issue": 110,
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
        "red": {"command": "bash scripts/run_r2_conv_red.sh",
                "exit_code": 0,
                "evidence": "docs/evidence/R2-conv/red.log"},
        "green": {"command": "bash scripts/run_r2_conv_final_evidence.sh",
                  "exit_code": 0,
                  "evidence": "docs/evidence/R2-conv/green.log"},
        "negative": {"command": ".venv/bin/python scripts/r2_negative_probes.py",
                     "exit_code": 0,
                     "evidence": "docs/evidence/R2-conv/negative.log"},
        "conv_eval": {"command": ".venv/bin/python scripts/run_r2_conv_eval.py",
                      "exit_code": 0,
                      "evidence": "docs/evidence/R2-conv/eval/conv_eval.json"},
    },
    "limitations": [
        "The deterministic resolver is a heuristic contract (pronoun, ellipsis, relative time "
        "against the last user turns): it composes only the user's own words, so a follow-up "
        "whose meaning needs real semantics (irony, novel reference) resolves to a mechanical "
        "reading that is always shown as 'Interpreted as' — never silently.",
        "The SLM conversation window includes prior assistant turns (which quote document "
        "text); the A07 injection guard still applies to every generated answer, but a hostile "
        "conversation can waste the SLM opt-in turn (it degrades to passages, visible).",
        "A server killed with SIGKILL (not SIGTERM) skips the atexit wipe; the spool files "
        "then survive only until their TTL (the sweeper removes them) — recovery-only, never "
        "permanent.",
        "`folderchat reset` from a second process removes the spool files of a RUNNING server "
        "but cannot reach that server's in-memory sessions; they vanish at their next end/TTL "
        "(files are gone immediately).",
        "What a green suite does not prove: resolution quality beyond the committed eval set, "
        "conversational accuracy on other corpora, or behaviour on hardware not tested.",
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
print(f"gen_r2_conv_summary: A27-A30 -> {out}")
for aid in sorted(acceptance):
    print(f"  {aid}: {acceptance[aid]['status']}")
if bad:
    print(f"NOT ALL PASS: {bad}")
print(f"source_digest: {summary['source_digest']}")
