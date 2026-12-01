#!/usr/bin/env python3
"""Run the R2 conversation eval (A27/A30, issue #110) and write the evidence
JSON (docs/evidence/R2-conv/eval/conv_eval.json).

Everything is MEASURED with the real pinned components on this project's
fixtures, whatever the numbers are:

  deterministic   the deterministic follow-up resolver's exact-match accuracy
                  against the committed gold rewrites (fixtures/conv_eval.jsonl
                  is the executable contract);
  retrieval       raw follow-up vs RESOLVED question recall@8 on the gold file —
                  the honest "answerable only via context" contrast, per item;
  slm_rewrite     the pinned SLM asked to rewrite each follow-up standalone —
                  measured against the same golds, raw outputs committed;
  slm_conversational  the REAL conversational path per item (resolve → retrieve
                  with the resolved question → SLM answer with the bounded
                  history window): gold-answer surfacing, not-found rate,
                  verified citations, raw captures;
  window          the bounded conversation window measured with the model's own
                  tokenizer (worst case: N turns at the per-turn cap);
  ship_rule       applied BY MACHINE: the SLM-assisted rewrite ships only if its
                  exact accuracy >= deterministic + 0.10 AND >= 0.80 absolute;
                  otherwise the deterministic resolver ships and the numbers
                  are published.

--verify recomputes the deterministic + retrieval + window parts on this tree
(no model loads) and asserts the committed evidence reproduces.

Usage (from the project root):
  .venv/bin/python scripts/run_r2_conv_eval.py            # full run (with SLM)
  .venv/bin/python scripts/run_r2_conv_eval.py --no-slm   # skip the SLM parts
  .venv/bin/python scripts/run_r2_conv_eval.py --verify   # recompute + assert
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

OUT_DEFAULT = ROOT / "docs" / "evidence" / "R2-conv" / "eval" / "conv_eval.json"
FIXTURE = ROOT / "fixtures" / "conv_eval.jsonl"
SCRATCH = ROOT / ".cache" / "r2-conv-eval"
SHIP_RULE = ("the SLM-assisted rewrite ships only if its exact-match accuracy on "
             "fixtures/conv_eval.jsonl is >= the deterministic resolver's + 0.10 "
             "AND >= 0.80 absolute; otherwise the deterministic resolver ships and "
             "the SLM's numbers are published")


def _items() -> list[dict]:
    return [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def _index_corpus(data_dir: pathlib.Path) -> None:
    env = dict(os.environ)
    env["FOLDERCHAT_DATA_DIR"] = str(data_dir)
    proc = subprocess.run([sys.executable, "-m", "folderchat", "add", "fixtures/corpus"],
                          cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=1200)
    if proc.returncode != 0:
        raise SystemExit(f"indexing the fixture corpus failed:\n{proc.stdout[-2000:]}\n{proc.stderr[-500:]}")


def measure_deterministic() -> dict:
    from folderchat.conversation import Turn, resolve_followup

    per_item = []
    correct = 0
    for item in _items():
        turns = [Turn(role=t["role"], text=t["text"]) for t in item["turns"]]
        res = resolve_followup(item["followup"], turns)
        match = res.resolved == item["gold_resolved"]
        correct += match
        per_item.append({"id": item["id"], "resolved": res.resolved, "method": res.method,
                         "gold": item["gold_resolved"], "match": bool(match)})
    return {"accuracy": correct / len(_items()), "per_item": per_item}


def measure_retrieval(data_dir: pathlib.Path, det: dict) -> dict:
    """The honest contrast: does the RAW follow-up retrieve the gold file, and
    does the RESOLVED question? Per item, committed whatever the answer."""
    from folderchat.retrieve import retrieve

    resolved_by_id = {entry["id"]: entry["resolved"] for entry in det["per_item"]}
    per_item = []
    raw_hits = resolved_hits = total = 0
    for item in _items():
        if not item.get("gold_file"):
            continue
        total += 1
        raw = retrieve(item["followup"], k=8, mode="hybrid", data_dir=data_dir)
        res = retrieve(resolved_by_id[item["id"]], k=8, mode="hybrid", data_dir=data_dir)
        raw_hit = any(h["file"] == item["gold_file"] for h in raw)
        resolved_hit = any(h["file"] == item["gold_file"] for h in res)
        raw_hits += raw_hit
        resolved_hits += resolved_hit
        per_item.append({"id": item["id"], "gold_file": item["gold_file"],
                         "raw_hit": bool(raw_hit), "resolved_hit": bool(resolved_hit)})
    return {"items": total, "raw_recall_at_8": raw_hits / total, "resolved_recall_at_8":
            resolved_hits / total, "context_decisive": [e["id"] for e in per_item
                                                        if e["resolved_hit"] and not e["raw_hit"]],
            "per_item": per_item}


def _slm_rewrite_one(llm: object, item: dict) -> str:
    lines = ["Rewrite the follow-up question as one standalone question. "
             "Answer with the standalone question only."]
    for turn in item["turns"]:
        lines.append(f"{turn['role'].capitalize()}: {turn['text']}")
    lines.append(f"Follow-up: {item['followup']}")
    lines.append("Standalone question:")
    prompt = "\n".join(lines)
    out = llm.create_completion(  # type: ignore[attr-defined]
        prompt, max_tokens=96, temperature=0.1, stop=["\n"], echo=False)
    return str(out["choices"][0]["text"]).strip()


def measure_slm_rewrite() -> dict:
    import llama_cpp

    from folderchat.config import load_manifest, resolve_model_path

    manifest = load_manifest()
    entry = manifest["roles"]["answer"]
    if entry.get("url") is None:
        return {"skipped": "no answer model pinned (passages baseline)", "accuracy": 0.0,
                "per_item": []}
    path = resolve_model_path(entry)
    n_ctx = int(entry.get("context_length") or 4096)
    llm = llama_cpp.Llama(model_path=str(path), n_ctx=n_ctx, n_threads=4, n_gpu_layers=0,
                          verbose=False, seed=42)
    per_item = []
    correct = 0
    try:
        for item in _items():
            out = _slm_rewrite_one(llm, item)
            match = _norm(out) == _norm(item["gold_resolved"])
            correct += match
            per_item.append({"id": item["id"], "output": out, "gold": item["gold_resolved"],
                             "match": bool(match)})
    finally:
        del llm
    return {"accuracy": correct / len(_items()), "per_item": per_item}


def measure_slm_conversational(data_dir: pathlib.Path, det: dict, limits: object) -> dict:
    """The REAL conversational path per context-dependent item: resolve →
    retrieve with the resolved question → SLM answer over the bounded history
    window (the webapp's SLM flow, minus the UI)."""
    from folderchat.conversation import Turn

    from folderchat.answer import AnswerEngine
    from folderchat.config import load_manifest, resolve_model_path
    from folderchat.retrieve import retrieve

    manifest = load_manifest()
    entry = manifest["roles"]["answer"]
    if entry.get("url") is None:
        return {"skipped": "no answer model pinned", "items": 0}
    engine = AnswerEngine(manifest, resolve_model_path(entry),
                          timeout_s=float(limits.answer_timeout_s),
                          max_tokens=int(limits.answer_max_tokens),
                          reserved_answer_tokens=int(limits.reserved_answer_tokens))
    resolved_by_id = {e["id"]: e["resolved"] for e in det["per_item"]}
    subset = [item for item in _items()
              if item.get("context_dependent") and item.get("gold_answer")]
    per_item = []
    surfaced = not_found = 0
    try:
        for item in subset:
            turns = [Turn(role=t["role"], text=t["text"]) for t in item["turns"]]
            window = [{"role": t.role, "text": t.text}
                      for t in turns[-limits.conv_window_turns:]]
            hits = retrieve(resolved_by_id[item["id"]], k=int(limits.retrieve_top_k),
                            mode="hybrid", data_dir=data_dir)
            included = hits[:int(limits.prompt_source_count)]
            result = engine.ask(resolved_by_id[item["id"]], included, history=window)
            gold = str(item["gold_answer"])
            if result.not_found:
                # the engine abstained: that is the EXPECTED outcome only for
                # gold answers that are themselves "not found …" items
                hit = gold.lower().startswith("not found")
                not_found += 1
            elif gold.lower().startswith("not found"):
                hit = False  # a gold "not found" item that got answered anyway
            else:
                amounts = re.findall(r"\$\d+(?:\.\d+)?", gold)
                if amounts:
                    hit = all(amount in result.answer_text for amount in amounts)
                else:
                    hit = _norm(gold) in _norm(result.answer_text)
            surfaced += bool(hit)
            per_item.append({
                "id": item["id"], "resolved_question": resolved_by_id[item["id"]],
                "not_found": bool(result.not_found), "not_found_reason": result.not_found_reason,
                "gold_answer": gold, "gold_surfaced": bool(hit and not result.not_found),
                "answer_text": result.answer_text, "citations": len(result.citations),
                "citations_attempted": result.citations_attempted,
                "latency_full_s": result.latency_full_s,
                "retrieved_files": sorted({h["file"] for h in hits}),
                "raw": result.raw[-1500:],
            })
    finally:
        engine.close()
    return {"items": len(subset), "gold_answer_surfaced": surfaced, "not_found": not_found,
            "raw": per_item}


def measure_window(limits: object) -> dict:
    """Worst-case window measured with the model's own tokenizer (A30): N turns
    at the per-turn char cap. No model generation — tokenize only."""
    from folderchat.answer import AnswerEngine
    from folderchat.config import load_manifest, resolve_model_path

    manifest = load_manifest()
    entry = manifest["roles"]["answer"]
    if entry.get("url") is None:
        return {"n_turns": int(limits.conv_window_turns),
                "turn_max_chars": int(limits.conv_turn_max_chars),
                "measured_max_tokens": 0, "budget_tokens": 0,
                "skipped": "no answer model pinned"}
    engine = AnswerEngine(manifest, resolve_model_path(entry),
                          reserved_answer_tokens=int(limits.reserved_answer_tokens))
    n = int(limits.conv_window_turns)
    cap = int(limits.conv_turn_max_chars)
    history = [{"role": "user" if i % 2 == 0 else "assistant", "text": "z" * cap}
               for i in range(n)]
    assembled = engine.assemble_prompt("What is the travel reimbursement limit?", [], history=history)
    budget = int(engine.context_length) - int(limits.reserved_answer_tokens) - 8
    engine.close()
    return {"n_turns": n, "turn_max_chars": cap,
            "measured_max_tokens": int(assembled["history_tokens"]), "budget_tokens": budget}


def run(no_slm: bool) -> dict:
    from folderchat.config import load_limits

    limits = load_limits()
    det = measure_deterministic()
    SCRATCH.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="corpus-") as td:
        data_dir = pathlib.Path(td)
        _index_corpus(data_dir)
        retrieval = measure_retrieval(data_dir, det)
        if no_slm:
            slm_rewrite: dict = {"accuracy": 0.0, "per_item": [], "skipped": "no-slm"}
            conversational: dict = {"items": 0, "skipped": "no-slm", "raw": []}
        else:
            slm_rewrite = measure_slm_rewrite()
            conversational = measure_slm_conversational(data_dir, det, limits)
    window = measure_window(limits)
    should_enable = (float(slm_rewrite.get("accuracy", 0.0)) >= float(det["accuracy"]) + 0.10
                     and float(slm_rewrite.get("accuracy", 0.0)) >= 0.80)
    return {
        "slice": "R2-conv",
        "generated": __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
        "eval_set": "fixtures/conv_eval.jsonl",
        "deterministic": det,
        "retrieval_contrast": retrieval,
        "slm_rewrite": slm_rewrite,
        "slm_conversational": conversational,
        "window": window,
        "ship_rule": {"rule": SHIP_RULE, "enabled": bool(should_enable),
                      "verdict": "slm rewrite ships" if should_enable else
                      "deterministic resolver ships; the SLM rewrite numbers are published"},
    }


def verify(doc: dict) -> list[str]:
    problems: list[str] = []
    det = measure_deterministic()
    committed = doc.get("deterministic", {})
    if abs(float(committed.get("accuracy", -1)) - det["accuracy"]) > 1e-9:
        problems.append(f"deterministic accuracy {det['accuracy']} != committed "
                        f"{committed.get('accuracy')}")
    for entry in det["per_item"]:
        got = next((e for e in committed.get("per_item", []) if e["id"] == entry["id"]), None)
        if got is None:
            problems.append(f"{entry['id']} missing from the committed deterministic per-item")
        elif got["resolved"] != entry["resolved"]:
            problems.append(f"{entry['id']}: committed {got['resolved']!r} no longer reproduces "
                           f"({entry['resolved']!r})")
    SCRATCH.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=SCRATCH, prefix="verify-") as td:
        data_dir = pathlib.Path(td)
        _index_corpus(data_dir)
        retrieval = measure_retrieval(data_dir, det)
    for key in ("raw_recall_at_8", "resolved_recall_at_8"):
        got = retrieval[key]
        want = doc.get("retrieval_contrast", {}).get(key)
        if want is None or abs(float(want) - got) > 1e-9:
            problems.append(f"retrieval {key} {got} != committed {want}")
    window = measure_window(load_limits_for_verify())
    for key in ("n_turns", "turn_max_chars", "measured_max_tokens", "budget_tokens"):
        if int(window[key]) != int(doc.get("window", {}).get(key, -1)):
            problems.append(f"window {key} {window[key]} != committed {doc.get('window', {}).get(key)}")
    rule = doc.get("ship_rule", {})
    should = (float(doc.get("slm_rewrite", {}).get("accuracy", 0.0))
              >= float(det["accuracy"]) + 0.10
              and float(doc.get("slm_rewrite", {}).get("accuracy", 0.0)) >= 0.80)
    if bool(rule.get("enabled")) is not should:
        problems.append(f"ship rule enabled={rule.get('enabled')} disagrees with its own numbers")
    return problems


def load_limits_for_verify():
    from folderchat.config import load_limits

    return load_limits()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-slm", action="store_true",
                    help="skip the SLM measurements (deterministic + retrieval + window only)")
    ap.add_argument("--verify", action="store_true",
                    help="recompute the deterministic/retrieval/window parts and assert the "
                         "committed evidence reproduces (no SLM)")
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    args = ap.parse_args()

    if args.verify:
        doc = json.loads(pathlib.Path(args.out).read_text(encoding="utf-8"))
        problems = verify(doc)
        if problems:
            print("VERIFY FAILED:", file=sys.stderr)
            for problem in problems:
                print(f"  - {problem}", file=sys.stderr)
            return 1
        print("verify: the committed conversation eval reproduces on this tree "
              f"(det accuracy {doc['deterministic']['accuracy']:.3f}, "
              f"resolved recall {doc['retrieval_contrast']['resolved_recall_at_8']:.3f} "
              f"vs raw {doc['retrieval_contrast']['raw_recall_at_8']:.3f})")
        return 0

    doc = run(no_slm=args.no_slm)
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    det = doc["deterministic"]
    print(f"[conv-eval] deterministic resolution accuracy: {det['accuracy']:.3f} "
          f"({int(det['accuracy'] * len(det['per_item']))}/{len(det['per_item'])})")
    rc = doc["retrieval_contrast"]
    print(f"[conv-eval] retrieval contrast (gold-file recall@8): raw follow-up "
          f"{rc['raw_recall_at_8']:.3f} vs resolved {rc['resolved_recall_at_8']:.3f}; "
          f"context-decisive items: {rc['context_decisive']}")
    if "skipped" not in doc["slm_rewrite"]:
        print(f"[conv-eval] SLM-assisted rewrite accuracy: {doc['slm_rewrite']['accuracy']:.3f} "
              f"(deterministic {det['accuracy']:.3f})")
    if "skipped" not in doc["slm_conversational"]:
        c = doc["slm_conversational"]
        print(f"[conv-eval] SLM conversational (real path, {c['items']} items): gold surfaced "
              f"{c['gold_answer_surfaced']}, not_found {c['not_found']} — published as measured")
    print(f"[conv-eval] ship rule: {doc['ship_rule']['verdict']}")
    w = doc["window"]
    print(f"[conv-eval] bounded window: {w['n_turns']} turns x {w['turn_max_chars']} chars "
          f"= {w['measured_max_tokens']} tokens worst-case (budget {w['budget_tokens']})")
    print(f"[conv-eval] evidence -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
