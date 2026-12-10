#!/usr/bin/env python3
"""The I161 optional-reranker bench (issue #161 fix 4): a small local
cross-encoder over the top 20 fused hits, measured against the shipped hybrid
path — and shipped ONLY if it measures better, by machine.

For every reranker candidate pinned in bench_roles (reranker_candidate_*),
on every language eval set configured in config/languages.yaml:

  base_shipped  the EXACT shipped call today — retrieve(q, k=8): RRF over the
                16-deep legs, top 8 (what the product returns without a reranker)
  base_pool     the depth control — RRF over the same 40-deep legs the reranked
                path uses, top 8 of the 20-pool (isolates the reranker's ORDERING
                effect from the deeper candidate pool)
  rerank        the cross-encoder's top 8 of the 20 fused hits

Metrics per set (the plan's own: A03 recall@k/MRR; the S4 gold-span surfacing
of the shipped passages path; latency = median per-question rerank seconds over
the 20 pairs, recorded):

  recall@8, MRR, surfacing — the fraction of answerable questions where at
  least one gold span appears verbatim in a top-8 chunk / the reciprocal rank
  of the first gold-containing chunk / the gold span surfaces in the passages
  path's key sentences over the top-8.

THE MACHINE SHIP RULE (stated before the numbers, applied by this script):
a reranker ships iff, on EVERY enabled language (en, es): rerank recall@8 >=
base_shipped AND rerank MRR > base_shipped AND rerank surfacing >= base_shipped;
and on the refused language (ja — its keyword-results fallback still runs on
retrieval): rerank recall@8 >= base_shipped. Latency is recorded and published
(no invented ceiling; the honest cost of the feature). Among passing candidates
the winner is the higher en+es MRR gain, tie-broken by lower median en latency.

The verdict is applied to scripts/model_manifest.json BY MACHINE: ship ->
the winning bench_roles entry is promoted to roles.reranker (retrieve()'s
dormant hook activates; setup.sh/CI fetch and verify it like every role);
no ship -> the manifest is untouched and the numbers are published.
"""
from __future__ import annotations

import json
import pathlib
import re
import statistics
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))

OUT = ROOT / "docs" / "evidence" / "I161" / "reranker"
POOL = 20
K = 8

SETS = [
    {"code": "en", "qa": "fixtures/qa.jsonl", "corpus": "fixtures/corpus", "enabled": True},
    {"code": "es", "qa": "fixtures/qa_es.jsonl", "corpus": "fixtures/corpus_es", "enabled": True},
    {"code": "ja", "qa": "fixtures/qa_ja.jsonl", "corpus": "fixtures/corpus_ja", "enabled": False},
]
CANDIDATES = ["reranker_candidate_minilm", "reranker_candidate_bge_base"]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _load_reranker(name: str):
    manifest = json.loads((HERE / "model_manifest.json").read_text(encoding="utf-8"))
    entry = manifest["bench_roles"][name]
    from folderchat.rerank import load_reranker

    return load_reranker(entry, ROOT / ".cache" / "models")


def _fused_pool(question: str, data_dir: pathlib.Path, pool: int) -> list[dict]:
    """The RRF fusion over the 40-deep legs (retrieve() with k=pool, no reranker
    pinned — the manifest has no roles.reranker during the bench)."""
    from folderchat.retrieve import retrieve

    return retrieve(question, k=pool, mode="hybrid", data_dir=data_dir)


def _shipped(question: str, data_dir: pathlib.Path, k: int = K) -> list[dict]:
    from folderchat.retrieve import retrieve

    return retrieve(question, k=k, mode="hybrid", data_dir=data_dir)


def _metrics(qa_lines: list[dict], top8_of) -> dict:
    from folderchat.baseline import passages_answer

    hits_at = 0
    rr_sum = 0.0
    surfaced = 0
    for line in qa_lines:
        spans = [_norm(s["span"]) for s in line.get("gold_spans", [])]
        top = top8_of(line)
        found_rank = None
        for rank, chunk in enumerate(top, 1):
            text = _norm(chunk["text"])
            if any(s in text for s in spans):
                found_rank = rank
                break
        if found_rank is not None:
            hits_at += 1
            rr_sum += 1.0 / found_rank
        pa = passages_answer(line["question"], top)
        sentences = _norm(" ".join(pa["key_sentences"]))
        if any(s in sentences for s in spans):
            surfaced += 1
    n = len(qa_lines)
    return {"questions": n,
            "recall_at_k": round(hits_at / n, 4) if n else None,
            "mrr": round(rr_sum / n, 4) if n else None,
            "surfacing": round(surfaced / n, 4) if n else None}


def measure_set(code: str, qa_path: pathlib.Path, corpus: pathlib.Path) -> dict:
    from folderchat.config import load_limits
    from folderchat.indexer import add_source

    qa_lines = [json.loads(x) for x in qa_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    answerable = [e for e in qa_lines if e.get("type") in ("answerable", "multihop")
                  and e.get("gold_spans")]
    limits = load_limits()
    print(f"[{code}] {len(answerable)} answerable questions", flush=True)
    with tempfile.TemporaryDirectory(prefix=f"i161-rerank-{code}-") as td:
        data_dir = pathlib.Path(td)
        add_source(str(corpus), limits, data_dir=data_dir)
        pools: dict[str, list[dict]] = {}
        shipped: dict[str, list[dict]] = {}

        def _pool(line: dict) -> list[dict]:
            key = line["id"]
            if key not in pools:
                pools[key] = _fused_pool(line["question"], data_dir, POOL)
            return pools[key]

        def _ship(line: dict) -> list[dict]:
            key = line["id"]
            if key not in shipped:
                shipped[key] = _shipped(line["question"], data_dir)
            return shipped[key]

        out = {"base_shipped": _metrics(answerable, _ship),
               "base_pool": _metrics(answerable, lambda line: _pool(line)[:K])}
        for cand in CANDIDATES:
            scorer = _load_reranker(cand)
            reranked: dict[str, list[dict]] = {}
            latencies: list[float] = []

            def _rr(line: dict, _scorer=scorer, _cache=reranked,
                    _lat=latencies) -> list[dict]:
                key = line["id"]
                if key not in _cache:
                    pool = _pool(line)[:POOL]
                    t0 = time.monotonic()
                    scores = _scorer.score(_norm(line["question"]),
                                           [_norm(p.get("text", "")) for p in pool])
                    _lat.append(time.monotonic() - t0)
                    order = sorted(range(len(pool)), key=lambda i: -scores[i])
                    _cache[key] = [pool[i] for i in order[:K]]
                return _cache[key]

            out[cand] = _metrics(answerable, _rr)
            out[cand]["rerank_latency_s_median"] = (round(statistics.median(latencies), 4)
                                                     if latencies else None)
            print(f"[{code}] {cand}: {out[cand]} (rerank median "
                  f"{out[cand]['rerank_latency_s_median']}s)", flush=True)
    return out


def _passes_ship_rule(per_set: dict, cand: str) -> tuple[bool, dict]:
    """NO short-circuit: every set is evaluated and recorded — the published
    verdict carries the full per-set picture (the failing AND the passing
    sets), never just the first failure (the bench-consistency test asserts
    the verdict covers every measured set)."""
    detail = {}
    all_passed = True
    for s in SETS:
        code = s["code"]
        if code not in per_set:
            return False, {"error": f"set {code} missing"}
        base = per_set[code]["base_shipped"]
        rr = per_set[code][cand]
        checks = {
            "recall_not_worse": rr["recall_at_k"] >= base["recall_at_k"],
            "mrr_better": rr["mrr"] > base["mrr"],
            "surfacing_not_worse": rr["surfacing"] >= base["surfacing"],
        }
        if not s["enabled"]:
            # the refused language's keyword-results fallback still runs on
            # retrieval: its recall must not degrade; surfacing/MRR recorded
            checks = {"recall_not_worse": rr["recall_at_k"] >= base["recall_at_k"]}
        set_passed = all(checks.values())
        detail[code] = {"checks": checks, "passed": set_passed, "base": base, "rerank": rr}
        all_passed = all_passed and set_passed
    return all_passed, detail


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    bench_path = OUT / "bench.json"
    bench: dict = {"pool": POOL, "k": K, "loadavg_start": open("/proc/loadavg").read().split()[:3],
                   "sets": {}}
    if bench_path.is_file():
        prev = json.loads(bench_path.read_text(encoding="utf-8"))
        if prev.get("sets"):
            bench["sets"] = prev["sets"]  # checkpoint/resume per set
    for s in SETS:
        if s["code"] in bench["sets"]:
            print(f"[{s['code']}] already measured (checkpoint)", flush=True)
            continue
        bench["sets"][s["code"]] = measure_set(s["code"], ROOT / s["qa"], ROOT / s["corpus"])
        bench["loadavg_end"] = open("/proc/loadavg").read().split()[:3]
        bench_path.write_text(json.dumps(bench, indent=2) + "\n", encoding="utf-8")
    # the machine ship rule
    verdict = {"rule": ("on every enabled language: rerank recall@8 >= shipped AND MRR > shipped "
                        "AND surfacing >= shipped; on the refused language: recall@8 >= shipped; "
                        "latency recorded (no invented ceiling)"),
               "candidates": {}}
    passing: list[tuple[float, float, str]] = []
    for cand in CANDIDATES:
        ok, detail = _passes_ship_rule(bench["sets"], cand)
        mrr_gain = sum((bench["sets"][s["code"]][cand]["mrr"] or 0)
                       - (bench["sets"][s["code"]]["base_shipped"]["mrr"] or 0)
                       for s in SETS if s["enabled"])
        lat = bench["sets"]["en"][cand].get("rerank_latency_s_median") or 0.0
        verdict["candidates"][cand] = {"ship": ok, "mrr_gain_en_es": round(mrr_gain, 4),
                                       "detail": detail}
        if ok:
            passing.append((mrr_gain, -lat, cand))
        print(f"{cand}: ship={ok} mrr_gain(en+es)={mrr_gain:+.4f}", flush=True)
    if passing:
        passing.sort(reverse=True)
        winner = passing[0][2]
        verdict["ship"] = True
        verdict["winner"] = winner
        verdict["reason"] = (f"{winner} measured better than the shipped hybrid path on every "
                             f"checked set (recall not worse, MRR strictly better, surfacing not "
                             f"worse on en+es; ja recall not worse)")
        manifest_path = HERE / "model_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entry = dict(manifest["bench_roles"][winner])
        entry["role_note"] = ("promoted by the I161 reranker bench's machine rule "
                              "(docs/evidence/I161/reranker/): measured better than the shipped "
                              "hybrid path on every checked set — recall@8 not worse, MRR "
                              "strictly better, surfacing not worse on en+es, ja recall not "
                              "worse; rerank latency per question recorded in the bench JSON. "
                              "Loaded by folderchat.rerank through the already-pinned "
                              "transformers/torch; fail-closed to the un-reranked order.")
        manifest.setdefault("roles", {})["reranker"] = entry
        manifest["updated"] = "2026-12-10"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        verdict["manifest_applied"] = "roles.reranker promoted (the dormant retrieve() hook activates)"
    else:
        verdict["ship"] = False
        verdict["winner"] = None
        verdict["reason"] = ("no reranker candidate measured better than the shipped hybrid path "
                             "under the stated rule; the manifest is untouched and these numbers "
                             "are the published record")
    out_path = OUT / "verdict.json"
    out_path.write_text(json.dumps(verdict, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in verdict.items() if k != "candidates"}, indent=1))
    print(f"-> {out_path}")
    print("reranker bench: DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
