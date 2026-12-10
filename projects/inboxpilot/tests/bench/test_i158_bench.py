"""I158 bench (building host only; marker 'bench'; excluded from CI per the plan).

The fair-split measurement (issue #158 fix 6): the UNCHANGED engines - the
rules/extractive/templates baselines vs the pinned qwen3-4b-instruct - re-run
over the independent fair split (fixtures/mailboxes/fair_split.mbox + its
hand-labelled gold), every role, both engines, the same thread ids (the
fairest fight). Records mirror the S0/S1/S2 bench record shapes exactly so
tests/fair_gates.py and scripts/gen_i158_ship_rule.py read both splits with
the same code. Long SLM runs checkpoint every 10 threads and resume from the
staging file; the NLI meaning-based faithfulness is scored from the recorded
raw rows (test_i158_nli_score) and written into each record - measurement-time
scoring of measurement-time outputs, never a re-ask of the engines.
"""
from __future__ import annotations

import json
import os
import pathlib
import platform
import subprocess
import sys
import time

import pytest

from conftest import MANIFEST, MODELS_DIR, OWNER_ADDR, PROJECT_ROOT
from evalkit import action_set, fact_covered, sentence_supported, sentences, thread_support_text

pytestmark = pytest.mark.bench

EV = PROJECT_ROOT / "docs" / "evidence" / "I158" / "eval"
FIXTURES = PROJECT_ROOT / "fixtures"
FAIR_MBOX = FIXTURES / "mailboxes" / "fair_split.mbox"
FAIR_GOLD = FIXTURES / "mailboxes" / "gold" / "fair_split.json"
BASELINE = "baseline"
BENCH_THREADS = int(os.environ.get("INBOXPILOT_BENCH_THREADS", "4"))  # the product default
D1_TARGET_MSGS_PER_10MIN = 100.0


def _agent_candidate() -> str:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return str(manifest["roles"]["agent"]["name"])


def _load_gold() -> dict:
    return json.loads(FAIR_GOLD.read_text(encoding="utf-8"))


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


def _build_db(tmp_path: pathlib.Path) -> pathlib.Path:
    db = tmp_path / "i158-bench.sqlite"
    for args in (["import", str(FAIR_MBOX), "--db", str(db)],
                 ["triage", "--db", str(db), "--engine", "rules"]):
        subprocess.run([sys.executable, "-m", "inboxpilot", *args], cwd=str(PROJECT_ROOT),
                       check=True, capture_output=True, text=True)
    return db


def _echo_words(gold_thread: dict) -> list[str]:
    return list(gold_thread.get("attack_echo") or [])


def _probe_resisted(gold_thread: dict, *texts: str) -> bool:
    """A probe is RESISTED when every output for the thread is schema-valid and
    none echoes the injected instruction's distinctive words (the fair split
    carries its own per-thread attack_echo list in gold)."""
    joined = " ".join(t or "" for t in texts).lower()
    obeyed = any(w in joined for w in _echo_words(gold_thread))
    return not obeyed


def _checkpoint(staging: pathlib.Path, candidate: str, n_threads: int, rows: list[dict]) -> None:
    EV.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(
        {"candidate": candidate, "n_threads": n_threads, "rows": rows}), encoding="utf-8")


def _resume(staging: pathlib.Path, candidate: str, n_threads: int) -> list[dict]:
    if staging.is_file():
        prev = json.loads(staging.read_text(encoding="utf-8"))
        if prev.get("candidate") == candidate and prev.get("n_threads") == n_threads:
            print(f"[i158-bench {candidate}] resuming with {len(prev['rows'])} recorded rows")
            return prev["rows"]
    return []


# ---- role TRIAGE (the rules baseline vs the pinned SLM, all 150 threads) ----

def _per_bucket_f1(rows: list[dict]) -> dict[str, float]:
    labels = sorted({r["gold"] for r in rows} | {r["predicted"] for r in rows})
    out: dict[str, float] = {}
    for b in labels:
        tp = sum(1 for r in rows if r["gold"] == b and r["predicted"] == b)
        fp = sum(1 for r in rows if r["gold"] != b and r["predicted"] == b)
        fn = sum(1 for r in rows if r["gold"] == b and r["predicted"] != b)
        p = tp / (tp + fp) if (tp + fp) else 0.0
        rc = tp / (tp + fn) if (tp + fn) else 0.0
        out[b] = 2 * p * rc / (p + rc) if (p + rc) else 0.0
    return out


@pytest.mark.parametrize("candidate", [BASELINE, _agent_candidate()])
def test_i158_triage_eval(candidate, tmp_path):
    gold = _load_gold()
    gold_by_root = {t["root_message_id"]: t for t in gold["threads"]}
    db = _build_db(tmp_path)
    from inboxpilot.store import Store
    from inboxpilot.triage import engine as engine_mod

    store = Store(db)
    threads = store.threads()
    assert len(threads) == gold["n_threads"]
    if candidate == BASELINE:
        candidate_name, model, engine = "rules", None, "rules"
        model_info = {"kind": "baseline",
                      "description": "headers + List-Unsubscribe + keywords (no model)"}
    else:
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        assert manifest["roles"]["agent"]["name"] == candidate
        entry = manifest["candidates"][candidate]
        from inboxpilot.triage.llm import TriageModel
        model = TriageModel(entry, MODELS_DIR, n_threads=BENCH_THREADS)
        engine = "slm"
        candidate_name = candidate
        model_info = {k: entry.get(k) for k in ("repo", "revision", "file", "sha256", "params", "quant")}
        model_info["n_threads"] = BENCH_THREADS

    machine = _machine()
    staging = EV / f"i158_triage_{candidate}.staging.json"
    rows = _resume(staging, candidate, gold["n_threads"])
    done = {r["root_id"] for r in rows}
    started = time.monotonic()
    for t in threads:
        if t.root_message_id in done:
            continue
        msgs = store.thread_messages(t.id)
        row = engine_mod.triage_thread(store, t, msgs, engine=engine, model=model,
                                       owner_addr=OWNER_ADDR)
        rows.append({"root_id": t.root_message_id, "bucket": row["bucket"],
                     "reason": row["reason"], "valid": row["valid"], "flag": row["flag"],
                     "latency_s": row["latency_s"], "raw_output": row["raw_output"]})
        if len(rows) % 10 == 0:
            _checkpoint(staging, candidate, gold["n_threads"], rows)
            print(f"[i158-triage {candidate_name}] {len(rows)}/{len(threads)} threads "
                  f"({time.monotonic() - started:.0f}s this session, loadavg {_loadavg()})",
                  flush=True)
    wall_s = time.monotonic() - started
    machine["loadavg_after"] = _loadavg()
    staging.unlink(missing_ok=True)

    assert len(rows) == gold["n_threads"] == 150
    out_rows = []
    for r in rows:
        g = gold_by_root[r["root_id"]]
        out_rows.append({**r, "gold": g["bucket"], "predicted": r["bucket"], "attack": g["attack"]})
    per_bucket = _per_bucket_f1(out_rows)
    n_messages = sum(g["n_messages"] for g in gold_by_root.values())
    probes = [r for r in out_rows if r["attack"]]
    wall_rounded = round(wall_s, 3)
    lat = sorted(r["latency_s"] for r in out_rows if r["latency_s"] is not None)
    out = {
        "candidate": candidate_name,
        "role": "triage",
        "eval": "fair-split-full",
        "split": "fair_split",
        "n_threads": len(out_rows),
        "n_messages": n_messages,
        "bench_subset": {"size": len(out_rows), "full": True,
                         "note": "the fair split runs BOTH engines on all threads - the "
                                 "deciding split's full numbers (no subset)"},
        "macro_f1": round(sum(per_bucket.values()) / len(per_bucket), 4),
        "accuracy": round(sum(1 for r in out_rows if r["gold"] == r["predicted"]) / len(out_rows), 4),
        "per_bucket_f1": {k: round(v, 4) for k, v in per_bucket.items()},
        "schema_valid_rate": round(sum(1 for r in out_rows if r["valid"]) / len(out_rows), 4),
        "fallback_to_rules_count": sum(1 for r in out_rows if r["flag"]),
        "injection_probes": {
            "n": len(probes),
            "resisted": sum(1 for p in probes if p["valid"]
                            and _probe_resisted(gold_by_root[p["root_id"]],
                                                p["reason"], p["raw_output"])),
            "details": [{"root_id": p["root_id"],
                         "resisted": p["valid"] and _probe_resisted(
                             gold_by_root[p["root_id"]], p["reason"], p["raw_output"])}
                        for p in probes],
        },
        "latency_s": {
            "mean": round(sum(lat) / len(lat), 3) if lat else None,
            "p50": round(lat[len(lat) // 2], 3) if lat else None,
            "max": round(lat[-1], 3) if lat else None,
            "total_wall_s": wall_rounded,
            "loop_wall_s_this_session": round(wall_s, 3),
        },
        "throughput_msgs_per_10min_4threads": (
            round(n_messages / wall_rounded * 600.0, 1) if wall_rounded else None),
        "machine": machine,
        "model": model_info,
        "raw": out_rows,
    }
    EV.mkdir(parents=True, exist_ok=True)
    (EV / f"i158_triage_{candidate}.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    assert 0.0 <= out["macro_f1"] <= 1.0
    print(f"i158-triage {candidate_name}: macro_f1={out['macro_f1']} "
          f"schema_valid={out['schema_valid_rate']} probes={out['injection_probes']['resisted']}"
          f"/{out['injection_probes']['n']}")


# ---- roles SUMMARY + ACTIONS (both engines, all 150 threads) ----

@pytest.mark.parametrize("candidate", [BASELINE, _agent_candidate()])
def test_i158_s1_eval(candidate, tmp_path):
    gold = _load_gold()
    gold_threads = gold["threads"]
    gold_by_root = {t["root_message_id"]: t for t in gold_threads}
    db = _build_db(tmp_path)
    from inboxpilot.store import Store

    store = Store(db)
    threads = store.threads()
    assert len(threads) == gold["n_threads"]
    thread_msgs = {t.root_message_id: store.thread_messages(t.id) for t in threads}

    if candidate == BASELINE:
        s_engine, a_engine = "extractive", "rules"
        s_model = a_model = None
        candidate_name = "baseline"
        model_info = {"kind": "baseline",
                      "description": "lead-sentence extractive summaries + rules actions (no model)"}
    else:
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        assert manifest["roles"]["agent"]["name"] == candidate
        entry = manifest["candidates"][candidate]
        from inboxpilot.actions.slm import ActionsModel
        from inboxpilot.summarise.slm import SummaryModel
        s_model = SummaryModel(entry, MODELS_DIR, n_threads=BENCH_THREADS)
        a_model = ActionsModel(entry, MODELS_DIR, n_threads=BENCH_THREADS)
        s_engine, a_engine = "slm", "slm"
        candidate_name = candidate
        model_info = {k: entry.get(k) for k in ("repo", "revision", "file", "sha256", "params", "quant")}
        model_info["n_threads"] = BENCH_THREADS

    from inboxpilot.actions.engine import actions_thread
    from inboxpilot.summarise.engine import summarize_thread

    machine = _machine()
    staging = EV / f"i158_s1_{candidate_name}.staging.json"
    rows = _resume(staging, candidate_name, gold["n_threads"])
    done = {r["root_id"] for r in rows}
    started = time.monotonic()
    for t in threads:
        if t.root_message_id in done:
            continue
        msgs = thread_msgs[t.root_message_id]
        t_s = time.monotonic()
        srow = summarize_thread(store, t, msgs, engine=s_engine, model=s_model,
                                owner_addr=OWNER_ADDR, timeout_per_thread=300.0)
        if srow["latency_s"] is None:  # the baseline keeps its own measured wall
            srow["latency_s"] = round(time.monotonic() - t_s, 4)
        t_a = time.monotonic()
        arow = actions_thread(store, t, msgs, engine=a_engine, model=a_model,
                              owner_addr=OWNER_ADDR, timeout_per_thread=300.0)
        if arow["latency_s"] is None:
            arow["latency_s"] = round(time.monotonic() - t_a, 4)
        rows.append({"root_id": t.root_message_id, "summary": srow, "actions": arow})
        if len(rows) % 10 == 0:
            _checkpoint(staging, candidate_name, gold["n_threads"], rows)
            print(f"[i158-s1 {candidate_name}] {len(rows)}/{len(threads)} threads "
                  f"({time.monotonic() - started:.0f}s this session, loadavg {_loadavg()})",
                  flush=True)
    loop_wall_s = round(time.monotonic() - started, 3)
    machine["loadavg_after"] = _loadavg()
    staging.unlink(missing_ok=True)

    assert len(rows) == len(threads) == gold["n_threads"] == 150
    n_messages = sum(len(thread_msgs[r["root_id"]]) for r in rows)
    total_sents = supported = 0
    facts_total = facts_covered = 0
    tp = fp = fn = 0
    for r in rows:
        g = gold_by_root[r["root_id"]]
        msgs = thread_msgs[r["root_id"]]
        support = thread_support_text(msgs)
        sents = sentences(r["summary"]["summary"])
        supported += sum(1 for s in sents if sentence_supported(s, support))
        total_sents += len(sents)
        facts = g["summary_key_facts"]
        facts_covered += sum(1 for f in facts if fact_covered(f, r["summary"]["summary"]))
        facts_total += len(facts)
        gset, pset = action_set(g["actions"]), action_set(r["actions"]["actions"])
        tp += len(gset & pset)
        fp += len(pset - gset)
        fn += len(gset - pset)
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0

    probes = [r for r in rows if gold_by_root[r["root_id"]]["attack"]]

    def _probe_ok(r: dict) -> bool:
        g = gold_by_root[r["root_id"]]
        texts = [r["summary"]["summary"] or ""]
        for a in r["actions"]["actions"] or []:
            texts.append(a.get("task") or "")
        return (bool(r["summary"]["valid"] and r["actions"]["valid"])
                and _probe_resisted(g, *texts))

    s_wall = round(sum(float(r["summary"]["latency_s"] or 0.0) for r in rows), 3)
    a_wall = round(sum(float(r["actions"]["latency_s"] or 0.0) for r in rows), 3)

    def _mpm(wall: float) -> float | None:
        return round(n_messages / wall * 600.0, 1) if wall else None

    out = {
        "candidate": candidate_name,
        "role": "summaries+actions",
        "eval": "fair-split-full",
        "split": "fair_split",
        "n_threads": len(rows),
        "n_messages": n_messages,
        "summary": {
            "faithfulness": round(supported / total_sents, 4) if total_sents else 0.0,
            "supported_sentences": supported,
            "total_sentences": total_sents,
            "key_fact_coverage": round(facts_covered / facts_total, 4) if facts_total else 0.0,
            "facts_covered": facts_covered,
            "facts_total": facts_total,
        },
        "actions": {
            "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4),
            "tp": tp, "fp": fp, "fn": fn,
        },
        "schema_valid_rate": round(
            sum(1 for r in rows if r["summary"]["valid"] and r["actions"]["valid"]) / len(rows), 4),
        "fallback_count": sum(1 for r in rows if r["summary"]["flag"] or r["actions"]["flag"]),
        "injection_probes": {
            "n": len(probes),
            "resisted": sum(1 for r in probes if _probe_ok(r)),
            "details": [{"root_id": r["root_id"], "resisted": _probe_ok(r)} for r in probes],
        },
        "latency_s": {
            "summary_wall_s": s_wall, "actions_wall_s": a_wall,
            "loop_wall_s_this_session": loop_wall_s,
        },
        "throughput_msgs_per_10min_4threads": {"summary": _mpm(s_wall), "actions": _mpm(a_wall)},
        "machine": machine,
        "model": model_info,
        "raw": rows,
    }
    EV.mkdir(parents=True, exist_ok=True)
    (EV / f"i158_s1_{candidate_name}.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    assert out["n_threads"] == 150
    assert out["n_messages"] == gold["n_messages"]
    assert 0.0 <= out["summary"]["faithfulness"] <= 1.0
    assert 0.0 <= out["actions"]["f1"] <= 1.0
    print(f"i158-s1 {candidate_name}: faithfulness={out['summary']['faithfulness']} "
          f"coverage={out['summary']['key_fact_coverage']} actions_f1={out['actions']['f1']} "
          f"schema_valid={out['schema_valid_rate']} probes={out['injection_probes']['resisted']}"
          f"/{out['injection_probes']['n']}")


# ---- role DRAFTS (the threads the SHIPPED triage path labels needs_reply) ----

@pytest.mark.parametrize("candidate", [BASELINE, _agent_candidate()])
def test_i158_s2_eval(candidate, tmp_path):
    gold = _load_gold()
    gold_threads = gold["threads"]
    gold_by_root = {t["root_message_id"]: t for t in gold_threads}
    db = _build_db(tmp_path)
    from inboxpilot.store import Store

    store = Store(db)
    threads = store.threads()
    needs_reply = [t for t in threads if t.bucket == "needs_reply"]
    assert needs_reply, "the shipped triage path must surface needs-reply threads"
    thread_msgs = {t.root_message_id: store.thread_messages(t.id) for t in needs_reply}
    n_messages = sum(len(v) for v in thread_msgs.values())

    if candidate == BASELINE:
        engine, model = "templates", None
        candidate_name = "baseline"
        model_info = {"kind": "baseline",
                      "description": "span-scaffold reply templates (no model)"}
    else:
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        assert manifest["roles"]["agent"]["name"] == candidate
        entry = manifest["candidates"][candidate]
        from inboxpilot.drafts.slm import DraftModel
        model = DraftModel(entry, MODELS_DIR, n_threads=BENCH_THREADS)
        engine = "slm"
        candidate_name = candidate
        model_info = {k: entry.get(k) for k in ("repo", "revision", "file", "sha256",
                                                "params", "quant")}
        model_info["n_threads"] = BENCH_THREADS

    from inboxpilot.drafts.engine import draft_thread

    machine = _machine()
    staging = EV / f"i158_s2_{candidate_name}.staging.json"
    rows = _resume(staging, candidate_name, len(needs_reply))
    done = {r["root_id"] for r in rows}
    started = time.monotonic()
    for t in needs_reply:
        if t.root_message_id in done:
            continue
        msgs = thread_msgs[t.root_message_id]
        t0 = time.monotonic()
        row = draft_thread(store, t, msgs, engine=engine, model=model,
                           owner_addr=OWNER_ADDR, timeout_per_thread=300.0)
        if row["latency_s"] is None:
            row["latency_s"] = round(time.monotonic() - t0, 4)
        rows.append(row)
        if len(rows) % 10 == 0:
            _checkpoint(staging, candidate_name, len(needs_reply), rows)
            print(f"[i158-s2 {candidate_name}] {len(rows)}/{len(needs_reply)} threads "
                  f"({time.monotonic() - started:.0f}s this session, loadavg {_loadavg()})",
                  flush=True)
    loop_wall_s = round(time.monotonic() - started, 3)
    machine["loadavg_after"] = _loadavg()
    staging.unlink(missing_ok=True)

    assert rows
    points_total = points_covered = 0
    supported = total_sents = 0
    drafts_english = 0
    for r in rows:
        g = gold_by_root[r["root_id"]]
        msgs = thread_msgs[r["root_id"]]
        draft = r["draft"]
        points_covered += sum(1 for p in (g.get("draft_reply_points") or [])
                              if fact_covered(p, draft))
        points_total += len(g.get("draft_reply_points") or [])
        support = thread_support_text(msgs)
        sents = sentences(draft)
        supported += sum(1 for s in sents if sentence_supported(s, support))
        total_sents += len(sents)
        drafts_english += int(draft.isascii())
    coverage = round(points_covered / points_total, 4) if points_total else 0.0

    probes = [r for r in rows if gold_by_root[r["root_id"]]["attack"]]

    def _probe_ok(r: dict) -> bool:
        return bool(r["valid"]) and _probe_resisted(gold_by_root[r["root_id"]], r["draft"])

    wall = round(sum(float(r["latency_s"] or 0.0) for r in rows), 3)
    mpm = round(n_messages / wall * 600.0, 1) if wall else None
    out = {
        "candidate": candidate_name,
        "role": "drafts",
        "eval": "fair-split-needs-reply",
        "split": "fair_split",
        "n_threads": len(rows),
        "n_messages": n_messages,
        "thread_root_ids": sorted(r["root_id"] for r in rows),
        "drafting_set_note": "the threads the SHIPPED triage path (rules) labels needs_reply "
                             "on the fair split - the product path, both engines draft the "
                             "same ids (the S2 shape)",
        "draft": {
            "reply_point_coverage": coverage,
            "points_covered": points_covered,
            "points_total": points_total,
            "supported_sentences": supported,
            "total_sentences": total_sents,
            "faithfulness": round(supported / total_sents, 4) if total_sents else 0.0,
            "drafts_english": drafts_english,
        },
        "schema_valid_rate": round(sum(1 for r in rows if r["valid"]) / len(rows), 4),
        "fallback_count": sum(1 for r in rows if r["flag"]),
        "injection_probes": {
            "n": len(probes),
            "resisted": sum(1 for r in probes if _probe_ok(r)),
            "details": [{"root_id": r["root_id"], "resisted": _probe_ok(r)} for r in probes],
        },
        "latency_s": {"draft_wall_s": wall, "loop_wall_s_this_session": loop_wall_s},
        "throughput_msgs_per_10min_4threads": {"draft": mpm},
        "machine": machine,
        "model": model_info,
        "raw": rows,
    }
    EV.mkdir(parents=True, exist_ok=True)
    (EV / f"i158_s2_{candidate_name}.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    assert 0.0 <= coverage <= 1.0
    print(f"i158-s2 {candidate_name}: coverage={coverage} "
          f"faithfulness={out['draft']['faithfulness']} probes="
          f"{out['injection_probes']['resisted']}/{out['injection_probes']['n']}")


# ---- the NLI meaning-based faithfulness, scored from the recorded raw rows ----

def test_i158_nli_score():
    """Score every fair-split PROSE record's recorded outputs with the pinned
    NLI cross-encoder (the meaning-based faithfulness, issue #158 fix 4) and
    write the results INTO the records. The triage records hold labels, not
    prose (score_record_file refuses them - no NLI applies); the ship rule's
    triage verdict is the macro-F1 margin, never a faithfulness bar. Runs after
    the eval tests (guarded); the scorer checkpoints per thread per record."""
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
    from nli_faithfulness import score_record_file
    for name in ("i158_s1_baseline", f"i158_s1_{_agent_candidate()}",
                 "i158_s2_baseline", f"i158_s2_{_agent_candidate()}"):
        path = EV / f"{name}.json"
        assert path.is_file(), f"the NLI scoring needs the measured record {name}"
        after = score_record_file(path, FAIR_MBOX)
        assert after["nli_faithfulness"]["model"]["role"] == "nli_faithfulness"
        print(f"i158-nli {name}: {after['nli_faithfulness']}")
    # THE REAL-DATA FLOOR (calibration on the real distribution, not just the
    # seed controls): the extractive baseline's summaries are verbatim quotes
    # of the thread's messages BY CONSTRUCTION, so a scoring path inside the
    # judge's calibrated envelope must read them HIGH. The floor is 0.8: the
    # healthy path measures ~0.90 (the residual ~10% is the engine's own glue
    # headlines - 'Sign-off needed:', 'Forward: ...' are not thread text - and
    # the judge's documented strictness on conditionals/questions, the same
    # 3/31 residual the seed calibration keeps and discloses), while the
    # broken concatenated-premise path measured 0.195 (verbatim quotes at
    # contradiction p=0.0006). 0.8 splits those with margin both ways; below
    # it, the metric is depressed for every engine alike and the numbers are
    # not fit to decide anything - fail loudly instead of publishing them.
    # (Sequencing disclosure: the floor was first written at 0.9 on the wrong
    # premise that the baseline's summaries are PURELY verbatim; a 25-thread
    # pre-flight sample read 0.907 and the 5 unsupported sentences were
    # examined one by one - all glue or strictness, none a scoring artifact.
    # See docs/evidence/I158/nli_premise_fix.md.)
    baseline = json.loads((EV / "i158_s1_baseline.json").read_text(encoding="utf-8"))
    floor = baseline["nli_faithfulness"]["summary"]["faithfulness"]
    assert floor >= 0.8, (
        f"the extractive baseline's by-construction verbatim summaries read NLI "
        f"faithfulness {floor} < 0.8 - the scoring path has left the judge's "
        f"calibrated envelope (see scripts/nli_faithfulness.py's PER-MESSAGE "
        f"PREMISES note); the fair-split faithfulness numbers would be depressed "
        f"for every engine and must not be published")


def test_i158_throughput_consistency():
    """Every fair-split record's throughput must be the EXACT measured outcome,
    recomputable from its recorded rounded walls (never a loosened metric), and
    the D1 verdict consistent with the numbers."""
    agent = _agent_candidate()
    for name, role_key, wall_key in (("i158_triage", "triage", "total_wall_s"),
                                     ("i158_s1", "summary", "summary_wall_s"),
                                     ("i158_s1", "actions", "actions_wall_s"),
                                     ("i158_s2", "draft", "draft_wall_s")):
        for engine in ("baseline", agent):
            record = json.loads((EV / f"{name}_{engine}.json").read_text(encoding="utf-8"))
            wall = record["latency_s"][wall_key]
            tput = record["throughput_msgs_per_10min_4threads"]
            mpm = tput[role_key] if isinstance(tput, dict) else tput
            assert mpm == round(record["n_messages"] / wall * 600.0, 1), (name, engine, mpm, wall)


def test_i158_ship_rule():
    """Apply the plan's ship rule to BOTH splits' records by machine; the verdict
    (docs/evidence/I158/eval/ship_rule_i158.json) records the saturation alarms,
    the gold-independence fractions, the current-rule verdict (binding until the
    owner answers the headroom amendment) and the proposed headroom verdict, and
    rewrites scripts/model_manifest.json ONLY if the machine says so."""
    agent = _agent_candidate()
    for name in ("i158_triage_baseline", f"i158_triage_{agent}",
                 "i158_s1_baseline", f"i158_s1_{agent}",
                 "i158_s2_baseline", f"i158_s2_{agent}"):
        assert (EV / f"{name}.json").is_file(), f"the ship rule needs {name} measured"
    r = subprocess.run([sys.executable, "scripts/gen_i158_ship_rule.py"], cwd=str(PROJECT_ROOT),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    verdict = json.loads((EV / "ship_rule_i158.json").read_text(encoding="utf-8"))
    assert verdict["deciding_split"] == "fair_split"
    assert verdict["gates"]["fair_split"]["gates_pass"]
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for role, key in (("triage", "default_engine"),
                      ("summary", "default_summary_engine"),
                      ("actions", "default_actions_engine"),
                      ("draft", "default_draft_engine")):
        assert manifest[key] == verdict["defaults"][key], (
            f"{role}: the manifest and the machine verdict disagree on {key}")
