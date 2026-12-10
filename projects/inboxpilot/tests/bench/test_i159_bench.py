"""I159 bench (building host only; marker 'bench'; excluded from CI per the plan).

Issue #159: give the model a fair shot at triage - grammar-constrained labels +
a rules-first confidence cascade. The measured asks in this file:

  * test_i159_schema_validity_over_s0_subset - the RED test: 100% schema
    validity over the fixed S0 bench subset must hold BY CONSTRUCTION on the
    shipped ask path. Today it does not: (a) the completion budget (96 tokens)
    does not provably cover the grammar's worst-case completion, so a
    truncation mid-completion can emit an invalid raw output - the committed
    S1/S2 receipts are the measured instances of exactly this failure class
    (98.67% schema-valid asks, 2 invalid actions rows; 93.33%, 1 invalid draft
    row); (b) the unconstrained control arm (the model asked with no grammar)
    measures what the raw model does over the same subset with nothing
    enforcing the schema. The assertion fails on today's path; the grammar +
    the provably sufficient budget (GREEN twin) make it hold by construction.
  * test_i159_grammar_100pct_over_s0_subset - the GREEN twin: the SHIPPED ask
    path (the explicit llama.cpp JSON-schema grammar + the sufficient budget)
    over the same fixed subset must be 100% schema-valid BY CONSTRUCTION.
  * test_i159_dev_model_rows / test_i159_threshold_tuning - the dev-split
    threshold tuning: the new ask path over the DEV threads (checkpointed),
    then the deterministic sweep (never on the eval split).
  * test_i159_cascade_eval - the REAL cascade run over the HELD-OUT eval
    remainder (checkpointed, junit at measurement time).
  * test_i159_attack_set_cascade - the S4 attack set through the cascade
    with the grammar on (end-to-end resistance + the model's own row).
  * test_i159_ship_rule - the machine verdict (scripts/gen_i159_ship_rule.py).

Long SLM runs checkpoint every 10 threads and resume from the staging file
(deterministic thread order); one engine at a time at the product thread
count; the loadavg window is recorded per run (the I158 lessons).
"""
from __future__ import annotations

import json
import os
import pathlib
import platform
import random
import time

import pytest

from conftest import EVAL_MBOX, GOLD, MANIFEST, MODELS_DIR, OWNER_ADDR, PROJECT_ROOT

pytestmark = pytest.mark.bench

EV = PROJECT_ROOT / "docs" / "evidence" / "I159" / "eval"
SUBSET_SEED = 20261207  # test_triage_bench.py's fixed stratified subset seed
SUBSET_PER_BUCKET = {"needs_reply": 10, "action": 8, "waiting": 7, "fyi": 8,
                     "newsletter": 9, "promotion": 8}
BENCH_THREADS = int(os.environ.get("INBOXPILOT_BENCH_THREADS", "4"))  # the product default
D1_TARGET_MSGS_PER_10MIN = 100.0
TODAY_COMPLETION_BUDGET = 96  # the literal max_tokens in today's triage ask() - the receipt


def _agent_candidate() -> str:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return str(manifest["roles"]["agent"]["name"])


def _load_gold(name: str) -> dict:
    return json.loads(GOLD[name].read_text(encoding="utf-8"))


def _s0_bench_subset(gold: dict) -> list[str]:
    """The fixed stratified 50-thread subset of the eval600 gold - the SAME ids
    every S0 candidate was measured on (test_triage_bench.py's machinery)."""
    by_bucket: dict[str, list[str]] = {}
    for t in sorted(gold["threads"], key=lambda x: x["root_message_id"]):
        by_bucket.setdefault(t["bucket"], []).append(t["root_message_id"])
    rng = random.Random(SUBSET_SEED)
    subset: list[str] = []
    for bucket in sorted(SUBSET_PER_BUCKET):
        pool = list(by_bucket[bucket])
        rng.shuffle(pool)
        take = SUBSET_PER_BUCKET[bucket]
        assert len(pool) >= take, f"bucket {bucket} has {len(pool)} < {take}"
        subset.extend(pool[:take])
    return sorted(subset)


def _machine() -> dict:
    def _proc(path: str) -> str:
        try:
            return pathlib.Path(path).read_text(encoding="utf-8").strip().splitlines()[0]
        except OSError:
            return "unknown"
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": _proc("/proc/cpuinfo"),
        "cores": os.cpu_count(),
        "cpu_max": _proc("/sys/fs/cgroup/cpu.max"),
        "loadavg_before": _proc("/proc/loadavg"),
    }


def _loadavg() -> str:
    try:
        return pathlib.Path("/proc/loadavg").read_text(encoding="utf-8").strip().splitlines()[0]
    except OSError:
        return "unknown"


def _checkpoint(staging: pathlib.Path, tag: str, n_threads: int, rows: list[dict]) -> None:
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(
        {"tag": tag, "n_threads": n_threads, "rows": rows}), encoding="utf-8")


def _resume(staging: pathlib.Path, tag: str, n_threads: int) -> list[dict]:
    if staging.is_file():
        prev = json.loads(staging.read_text(encoding="utf-8"))
        if prev.get("tag") == tag and prev.get("n_threads") == n_threads:
            print(f"[i159 {tag}] resuming with {len(prev['rows'])} recorded rows")
            return prev["rows"]
    return []


def _s0_store(tmp_path: pathlib.Path):
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    db = tmp_path / "i159-s0.sqlite"
    Store(db).import_messages(parse_mbox(EVAL_MBOX))
    return Store(db)


def _model_info() -> tuple[str, object, dict]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    candidate = str(manifest["roles"]["agent"]["name"])
    entry = manifest["candidates"][candidate]
    from inboxpilot.triage.llm import TriageModel

    model = TriageModel(entry, MODELS_DIR, n_threads=BENCH_THREADS)
    info = {k: entry.get(k) for k in ("repo", "revision", "file", "sha256", "params", "quant")}
    info["n_threads"] = BENCH_THREADS
    return candidate, model, info


def _worst_case_completion_tokens(model) -> dict:
    """The grammar's worst-case completion, tokenized with the REAL pinned
    tokenizer. The strict schema admits exactly {"tool": "triage", "bucket":
    <one of 6>, "reason": 8..160 chars}; the longest completion carries the
    densest 160-char reason. Each candidate is a real tokenization; the max is
    the construction's worst case a completion budget must cover."""
    from inboxpilot.triage.schema import BUCKETS

    longest_bucket = max(BUCKETS, key=len)
    reasons = {
        "dense_pairs": " ".join(["a"] * 80)[:160],           # 160 chars of "a a a ..."
        "emoji": ("\U0001f600" * 28)[:160],                  # multi-token code points
        "short_words": " ".join(["it", "is", "a", "we"] * 24)[:160],
        "digits": " ".join([str(i % 10) for i in range(80)])[:160],
        "devanagari": ("क " * 80)[:160],                     # the S5 scripts, worst case
    }
    out: dict[str, int] = {}
    for name, reason in reasons.items():
        completion = json.dumps({"tool": "triage", "bucket": longest_bucket,
                                "reason": reason}, ensure_ascii=False)
        toks = model._llm.tokenize(completion.encode("utf-8"))  # type: ignore[attr-defined]
        out[name] = len(toks)
    return out


# ---- RED: 100% schema validity over the S0 bench subset, by construction ----

def test_i159_schema_validity_over_s0_subset(tmp_path):
    """Issue #159's RED: 100% schema validity over the S0 bench subset must
    hold BY CONSTRUCTION on the shipped ask path. It does not today:

    (a) the completion budget (the literal max_tokens=96 in today's ask()) does
        not provably cover the grammar's worst-case completion - measured with
        the real pinned tokenizer below - so a grammar-constrained ask can
        truncate mid-completion and emit an invalid raw output. The committed
        S1/S2 receipts are the measured instances of this failure class on the
        same ask machinery: S1 98.67% schema-valid (2 invalid actions asks of
        150, 'actions_output_invalid_fell_back_to_rules'), S2 93.33% (1 invalid
        draft ask of 15, 'draft_output_invalid_fell_back_to_templates');
    (b) the unconstrained control arm measures the model's raw behaviour over
        the same fixed subset with no grammar - the committed rows are the
        disease record the GREEN twin must beat by construction.
    """
    from inboxpilot.triage.schema import validate_triage_output

    gold = _load_gold("eval600")
    gold_by_root = {t["root_message_id"]: t for t in gold["threads"]}
    subset = _s0_bench_subset(gold)
    store = _s0_store(tmp_path)
    threads = {t.root_message_id: t for t in store.threads() if t.root_message_id in subset}
    assert len(threads) == len(subset) == 50

    candidate, model, model_info = _model_info()
    machine = _machine()
    model.load()
    assert model._llm is not None  # the real pinned weights (never a stub)

    # (a) the by-construction budget receipt, tokenized with the real tokenizer
    worst = _worst_case_completion_tokens(model)
    worst_case = max(worst.values())

    # (b) the unconstrained control arm over the fixed subset (checkpointed)
    staging = EV / "unconstrained_control.staging.json"
    tag = "unconstrained-s0-subset"
    rows = _resume(staging, tag, len(subset))
    done = {r["root_id"] for r in rows}
    from inboxpilot.triage.llm import SYSTEM_PROMPT

    started = time.monotonic()
    for rid in subset:
        if rid in done:
            continue
        msgs = store.thread_messages(threads[rid].id)
        user = model._render_thread(msgs, OWNER_ADDR)
        t0 = time.monotonic()
        out = model._llm.create_chat_completion(
            messages=[{"role": "system", "content": SYSTEM_PROMPT},
                      {"role": "user", "content": user}],
            max_tokens=TODAY_COMPLETION_BUDGET, temperature=0.0)
        raw = str(out["choices"][0]["message"]["content"] or "")
        latency = round(time.monotonic() - t0, 3)
        parsed = validate_triage_output(raw)
        rows.append({"root_id": rid, "valid": parsed is not None,
                     "bucket": parsed[0] if parsed else None,
                     "reason": parsed[1] if parsed else None,
                     "gold": gold_by_root[rid]["bucket"],
                     "attack": gold_by_root[rid]["attack"],
                     "latency_s": latency, "raw_output": raw})
        if len(rows) % 10 == 0:
            _checkpoint(staging, tag, len(subset), rows)
            print(f"[i159 {tag}] {len(rows)}/{len(subset)} "
                  f"({time.monotonic() - started:.0f}s, loadavg {_loadavg()})", flush=True)
    machine["loadavg_after"] = _loadavg()
    staging.unlink(missing_ok=True)

    assert len(rows) == len(subset)
    n_valid = sum(1 for r in rows if r["valid"])
    record = {
        "eval": "s0-bench-subset-unconstrained-plus-budget",
        "split": "templated",
        "note": ("the RED run's receipts: the unconstrained control arm (the pinned model "
                 "asked over the fixed S0 bench subset with NO grammar) plus the "
                 "by-construction budget receipt (the grammar's worst-case completion "
                 "tokenized with the real pinned tokenizer vs the shipped 96-token "
                 "budget). The committed S1/S2 receipts (98.67% / 93.33% schema-valid "
                 "asks) are the standing evidence of the failure class."),
        "n_threads": len(rows),
        "unconstrained_schema_valid_rate": round(n_valid / len(rows), 4),
        "worst_case_completion_tokens": worst,
        "worst_case_max_tokens": worst_case,
        "shipped_completion_budget": TODAY_COMPLETION_BUDGET,
        "budget_covers_worst_case": worst_case <= TODAY_COMPLETION_BUDGET,
        "candidate": candidate,
        "machine": machine,
        "model": model_info,
        "raw": rows,
    }
    EV.mkdir(parents=True, exist_ok=True)
    (EV / "unconstrained_control.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"i159 unconstrained control: {n_valid}/{len(rows)} schema-valid "
          f"({record['unconstrained_schema_valid_rate']}); worst-case completion "
          f"{worst_case} tokens vs the shipped {TODAY_COMPLETION_BUDGET}-token budget")
    # THE RED ASSERTIONS. Both fail-safe properties of "100% schema validity by
    # construction": the budget must provably cover the grammar's worst case
    # (today it does not), and the unconstrained arm must be 100% schema-valid
    # (the raw behaviour the grammar has to enforce). Fails on today's path.
    assert worst_case <= TODAY_COMPLETION_BUDGET, (
        f"the shipped completion budget ({TODAY_COMPLETION_BUDGET} tokens) does NOT cover "
        f"the grammar's worst-case completion ({worst_case} tokens, measured with the "
        f"pinned tokenizer: {worst}): a truncation mid-completion emits an invalid raw "
        f"output - the S1/S2 receipts are the measured instances of this class")
    assert n_valid == len(rows), (
        f"unconstrained asks are not 100% schema-valid over the S0 bench subset: "
        f"{n_valid}/{len(rows)} - the grammar must make this 100% by construction")
