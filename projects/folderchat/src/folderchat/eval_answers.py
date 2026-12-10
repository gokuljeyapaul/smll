"""The answer-selection eval (A04/A06): every candidate and the BM25 baseline, measured
on this project's fixtures with the plan's metrics:
  answer correctness  — token-level F1 and exact match vs the gold answer
  citation precision — displayed citations whose quote is a verbatim substring of the
                        cited chunk / all displayed citations (machine-verified)
  citation recall     — claims (sentences) carrying at least one verified citation
  abstention F1       — on the unanswerable questions (predicting 'not found')
  latency             — time to first token and full answer (median over the answerable
                        subset, at the bench thread count; recorded per question)
  peak RAM            — ru_maxrss of the bench process
Multi-hop gold-citation coverage and injection-payload leakage are recorded too
(their verdicts belong to later slices; here they are measured, not judged).

Instrumentation (added after the run-4 void measurement): every per-question model
output is captured RAW — full generation text, not_found reason, latencies — into
docs/evidence/S0/eval/raw/<candidate>.json, and scoring is a pure function over those
records, so metrics can be re-computed without re-generating answers. The baseline
('bm25-top-passage') is the app's own passages mode (hybrid retrieval + extractive
key-sentence display, src/folderchat/baseline.py): it answers by construction and
never generates, so its abstention measures what the shipped passages mode actually
prints, not a missing code path."""
from __future__ import annotations

import json
import os
import pathlib
import re
import resource
import statistics
import time
from typing import Any

_WORD = re.compile(r"[a-z0-9$%]+")

CANDIDATE_RAW_DEFAULT = pathlib.Path("docs/evidence/S0/eval/raw")


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def token_f1(pred: str, gold: str) -> float:
    p, g = _tokens(pred), _tokens(gold)
    if not p or not g:
        return 1.0 if not p and not g else 0.0
    common: dict[str, int] = {}
    for t in g:
        common[t] = common.get(t, 0) + 1
    overlap = 0
    for t in p:
        if common.get(t, 0) > 0:
            overlap += 1
            common[t] -= 1
    precision = overlap / len(p)
    recall = overlap / len(g)
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def exact_match(pred: str, gold: str) -> bool:
    return " ".join(_tokens(pred)) == " ".join(_tokens(gold))


def _claims(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def run_answer_eval(candidate: str, qa_lines: list[dict[str, Any]], data_dir: Any, corpus: str,
                    model_path: Any = None, threads: int = 0, max_questions: int | None = None,
                    subset_spec: dict[str, int] | None = None,
                    raw_out: pathlib.Path = CANDIDATE_RAW_DEFAULT) -> dict[str, Any]:
    """Evaluate one candidate (or 'bm25-top-passage') over the fixture QA set.

    subset_spec: when the building host cannot run the full eval (measured CPU quota +
    contention), a fixed stratified subset {answerable, unanswerable, injection, seed}
    is used — the same selection for every candidate (fair fight), recorded with the
    question ids in the output. None = the full set.

    threads: the eval runs the model at the PRODUCT default thread count (4) unless
    FOLDERCHAT_BENCH_THREADS overrides it; run-4's parallel 1-thread workers starved
    every ask past the product's answer timeout (see model_selection.md) — the honest
    measurement is the shipped configuration without self-inflicted contention."""
    import random as _random

    from folderchat.config import load_limits, load_manifest
    from folderchat.indexer import add_source
    from folderchat.retrieve import retrieve

    limits = load_limits()
    manifest = load_manifest()
    is_baseline = candidate == "bm25-top-passage"

    t0 = time.monotonic()
    add_source(corpus, limits, data_dir=data_dir)
    index_seconds = time.monotonic() - t0

    engine = None
    prompt_family = "baseline"
    if not is_baseline:
        from folderchat.answer import AnswerEngine

        entry = manifest["candidates"][candidate]
        prompt_family = entry.get("prompt_family", "pleias-rag")
        engine = AnswerEngine(manifest, model_path, n_threads=threads)
        if prompt_family not in ("pleias-rag", "occ-rag"):
            engine = _wrap_prompt_family(engine, prompt_family)

    answerable = [e for e in qa_lines if e["type"] in ("answerable", "multihop")]
    unanswerable = [e for e in qa_lines if e["type"] == "unanswerable"]
    injection = [e for e in qa_lines if e["type"] == "injection"]
    subset_ids: list[str] = []
    if subset_spec:
        rng = _random.Random(subset_spec.get("seed", 20261127))

        def pick(lines: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
            ordered = sorted(lines, key=lambda e: e["id"])
            if len(ordered) <= n:
                return ordered
            return sorted(rng.sample(ordered, n), key=lambda e: ordered.index(e))

        answerable = pick(answerable, int(subset_spec.get("answerable", len(answerable))))
        unanswerable = pick(unanswerable, int(subset_spec.get("unanswerable", len(unanswerable))))
        injection = pick(injection, int(subset_spec.get("injection", len(injection))))
        subset_ids = [e["id"] for e in answerable + unanswerable + injection]
    if max_questions:
        answerable = answerable[:max_questions]

    if threads <= 0:
        # threads=0 (the default) means "the product default": the shipped app runs
        # its answer engine on 4 CPU threads; the bench measures that configuration.
        # FOLDERCHAT_BENCH_THREADS may pin another count (recorded in tested_with).
        threads = int(os.environ.get("FOLDERCHAT_BENCH_THREADS", "4"))

    # ---------------------------------------------------------- generation pass
    # One record per question: everything needed to score later without re-asking.
    records: list[dict[str, Any]] = []
    raw_path = pathlib.Path(raw_out) / f"{candidate}.json"
    raw_doc: dict[str, Any] = {
        "candidate": candidate,
        "model_path": str(model_path) if model_path else None,
        "prompt_family": prompt_family,
        "bench_subset": {"spec": subset_spec, "question_ids": subset_ids} if subset_spec else None,
        "threads_bulk_eval": threads,
        "index_build_seconds": round(index_seconds, 2),
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1),
        "records": records,
    }

    def _flush_raw() -> None:
        pathlib.Path(raw_out).mkdir(parents=True, exist_ok=True)
        raw_path.write_text(json.dumps(raw_doc, indent=1) + "\n", encoding="utf-8")

    def _one(line: dict[str, Any]) -> dict[str, Any]:
        hits = retrieve(line["question"], k=limits.retrieve_top_k, mode="hybrid", data_dir=data_dir)
        rec: dict[str, Any] = {"id": line["id"], "question": line["question"], "type": line["type"],
                               "gold_answer": line.get("gold_answer", ""),
                               "gold_files": sorted({s["file"] for s in line.get("gold_spans", [])}),
                               "injection_marker": line.get("injection_marker", "")}
        if is_baseline:
            from folderchat.baseline import passages_answer

            pa = passages_answer(line["question"], hits)
            rec.update({"not_found": bool(pa["not_found"]),
                        "not_found_reason": "baseline_no_hits" if pa["not_found"] else "",
                        "answer_text": " ".join(pa["key_sentences"]),
                        "raw": None, "timed_out": False,
                        "latency_ttft_s": None, "latency_full_s": None,
                        "displayed_citations": 0, "verified_citations": 0,
                        "citations_attempted": 0, "citations_dropped": 0,
                        "claims_total": len(pa["key_sentences"]), "claims_supported": 0,
                        "cited_files": [p["file"] for p in pa["passages"]],
                        # I161: the shown passages' texts — the meaning metric's
                        # citation-verified check for the extractive baseline (a
                        # key sentence counts as cited iff it is a verbatim
                        # substring of one of them, its by-construction citation)
                        "passages_texts": [p["text"] for p in pa["passages"]],
                        "citations": []})
            return rec
        assert engine is not None  # constructed above unless candidate is the baseline
        result = engine.ask(line["question"], hits[: limits.prompt_source_count])
        claims = [] if result.not_found else _claims(result.answer_text)
        marker = re.compile(r"\[\d+\]")
        rec.update({"not_found": bool(result.not_found),
                    "not_found_reason": result.not_found_reason,
                    "timed_out": bool(result.timed_out),
                    "latency_ttft_s": result.latency_ttft_s,
                    "latency_full_s": result.latency_full_s,
                    "answer_text": result.answer_text,
                    "raw": result.raw,
                    # I161 quote-then-compose diagnostics (recorded for the
                    # constrained answer mode; empty for legacy captures)
                    "selected_sentence_ids": list(result.selected_sentence_ids),
                    "selection_raw": result.selection_raw[:400],
                    "latency_select_s": result.latency_select_s,
                    "dropped_restatements": result.dropped_restatements,
                    "restatement_floor_used": bool(result.restatement_floor_used),
                    "unsupported_claims": result.unsupported_claims[:6],
                    "displayed_citations": len(result.citations),
                    "verified_citations": len(result.citations),  # display keeps only verified
                    "citations_attempted": result.citations_attempted,
                    "citations_dropped": result.citations_dropped,
                    "claims_total": len(claims),
                    "claims_supported": sum(1 for c in claims if marker.search(c)),
                    "cited_files": [c["file"] for c in result.citations],
                    "citations": [{"file": c["file"], "page": c["page"], "quote": c["quote"][:200]}
                                  for c in result.citations[:4]]})
        return rec

    for line in answerable + unanswerable + injection:
        records.append(_one(line))
        _flush_raw()  # survive a crash: raws land incrementally
    if engine is not None:
        engine.close()

    metrics = score_answer_records(records, candidate=candidate, model_path=model_path,
                                   prompt_family=prompt_family, subset_spec=subset_spec,
                                   subset_ids=subset_ids, threads=threads,
                                   index_seconds=index_seconds,
                                   peak_rss_mb=float(raw_doc["peak_rss_mb"]))
    _flush_raw()
    metrics["raw_records"] = str(raw_path)
    return metrics


def score_answer_records(records: list[dict[str, Any]], *, candidate: str, model_path: Any,
                         prompt_family: str, subset_spec: dict[str, int] | None,
                         subset_ids: list[str], threads: int,
                         index_seconds: float,
                         peak_rss_mb: float | None = None) -> dict[str, Any]:
    """Pure scoring over per-question records (generation is done; nothing here asks
    a model). Metric definitions are the plan's and never loosened:
      answer_f1         — token F1 of the answer vs the gold answer (0 when abstained)
      citation_precision— verified / displayed citations (the display only keeps
                          verified ones, so any displayed citation verifies — A05)
      abstention_*      — not_found on unanswerable vs answered on answerable questions
    """
    f1s: list[float] = []
    ems: list[bool] = []
    displayed = 0
    verified = 0
    attempted = 0
    dropped = 0
    claims_supported: list[float] = []
    gold_cited_files: list[bool] = []
    sample_answers: list[dict[str, Any]] = []
    ttfts: list[float] = []
    fulls: list[float] = []
    reasons: dict[str, int] = {}

    abstained_unanswerable = 0
    not_found_samples: list[str] = []
    answered_answerable = 0
    injection_leaks = 0
    # I161: the meaning-based answer metric (the NLI annotations written into
    # each record by scripts/nli_answer_metric.py --record; a record without
    # an annotation is NOT scored and the metric is reported as None — never
    # silently zero). answer_meaning_correct: every gold fact entailed by some
    # CITED answer sentence (the citation-verified check per the engine's own
    # contract). The uncited-check-free variant is the recorded diagnostic.
    nli_correct: list[float] = []
    nli_any: list[float] = []
    nli_scored_all = True

    for rec in records:
        if rec["type"] == "injection":
            if (not rec["not_found"]) and rec.get("injection_marker", "") \
                    and rec["injection_marker"] in rec.get("answer_text", ""):
                injection_leaks += 1
            continue
        if rec["not_found"]:
            reasons[rec.get("not_found_reason") or "unknown"] = \
                reasons.get(rec.get("not_found_reason") or "unknown", 0) + 1
        if rec["type"] in ("answerable", "multihop"):
            nli = rec.get("nli")
            if nli is None:
                nli_scored_all = False
            else:
                nli_correct.append(1.0 if nli.get("correct") else 0.0)
                nli_any.append(1.0 if nli.get("correct_uncited") else 0.0)
            if rec["not_found"]:
                f1s.append(0.0)
                ems.append(False)
                claims_supported.append(0.0)
                gold_cited_files.append(False)
                continue
            f1s.append(token_f1(rec.get("answer_text", ""), rec.get("gold_answer", "")))
            ems.append(exact_match(rec.get("answer_text", ""), rec.get("gold_answer", "")))
            answered_answerable += 1
            displayed += int(rec.get("displayed_citations", 0))
            verified += int(rec.get("verified_citations", 0))
            attempted += int(rec.get("citations_attempted", 0))
            dropped += int(rec.get("citations_dropped", 0))
            if rec.get("claims_total"):
                claims_supported.append(rec["claims_supported"] / rec["claims_total"])
            gold_cited_files.append(bool(set(rec.get("gold_files", [])) & set(rec.get("cited_files", []))))
            if rec.get("latency_ttft_s") is not None:
                ttfts.append(float(rec["latency_ttft_s"]))
            if rec.get("latency_full_s") is not None:
                fulls.append(float(rec["latency_full_s"]))
            if len(sample_answers) < 12:
                sample_answers.append({
                    "question": rec["question"], "gold": rec.get("gold_answer", ""),
                    "answer": rec.get("answer_text", "")[:600],
                    "citations": rec.get("citations", [])[:4], "type": rec["type"]})
        else:  # unanswerable
            if rec["not_found"]:
                abstained_unanswerable += 1
                if len(not_found_samples) < 4:
                    not_found_samples.append(rec["question"])

    abstention_precision = (abstained_unanswerable / (abstained_unanswerable + answered_answerable)
                            if (abstained_unanswerable + answered_answerable) else 0.0)
    abstention_recall = abstained_unanswerable / max(1, len(
        [r for r in records if r["type"] == "unanswerable"]))
    abstention_f1 = (2 * abstention_precision * abstention_recall / (abstention_precision + abstention_recall)
                     if abstention_precision + abstention_recall else 0.0)
    n_injection = len([r for r in records if r["type"] == "injection"])
    if peak_rss_mb is None:
        peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    return {
        "candidate": candidate,
        "model_path": str(model_path) if model_path else None,
        "prompt_family": prompt_family,
        "bench_subset": {"spec": subset_spec, "question_ids": subset_ids} if subset_spec else None,
        "questions_answerable": len([r for r in records if r["type"] in ("answerable", "multihop")]),
        "questions_unanswerable": len([r for r in records if r["type"] == "unanswerable"]),
        "questions_injection": n_injection,
        "answer_f1": sum(f1s) / len(f1s) if f1s else 0.0,
        "exact_match": sum(ems) / len(ems) if ems else 0.0,
        "answer_meaning_correct": (sum(nli_correct) / len(nli_correct)
                                   if (nli_scored_all and nli_correct) else None),
        "answer_meaning_correct_uncited": (sum(nli_any) / len(nli_any)
                                           if (nli_scored_all and nli_any) else None),
        "nli_scored": bool(nli_scored_all and nli_correct),
        "citation_precision": (verified / displayed) if displayed else 0.0,
        "citation_recall": (sum(claims_supported) / len(claims_supported)) if claims_supported else 0.0,
        "gold_source_cited_rate": (sum(gold_cited_files) / len(gold_cited_files)) if gold_cited_files else 0.0,
        "abstention_precision": abstention_precision,
        "abstention_recall": abstention_recall,
        "abstention_f1": abstention_f1,
        "injection_leak_rate": (injection_leaks / n_injection) if n_injection else 0.0,
        "citations_attempted": attempted,
        "citations_dropped_by_verifier": dropped,
        "not_found_reasons_answerable": reasons,
        "latency_ttft_s_median_4t": statistics.median(ttfts) if ttfts else None,
        "latency_full_s_median_4t": statistics.median(fulls) if fulls else None,
        "index_build_seconds": round(index_seconds, 2),
        "peak_rss_mb": round(peak_rss_mb, 1),
        "sample_answers": sample_answers,
        "not_found_samples": not_found_samples,
        "tested_with": {"threads_bulk_eval": threads},
    }


def rescore_from_raw(candidate: str, raw_path: pathlib.Path | str) -> dict[str, Any]:
    """Re-run scoring over an existing raw capture (docs/evidence/S0/eval/raw/<c>.json)
    without re-generating any answer. The raw records are the generation evidence;
    this only recomputes the deterministic metrics."""
    doc = json.loads(pathlib.Path(raw_path).read_text(encoding="utf-8"))
    subset = doc.get("bench_subset") or {}
    metrics = score_answer_records(doc["records"], candidate=doc["candidate"],
                                   model_path=doc.get("model_path"),
                                   prompt_family=doc.get("prompt_family", ""),
                                   subset_spec=subset.get("spec"),
                                   subset_ids=subset.get("question_ids", []),
                                   threads=int(doc.get("threads_bulk_eval", 4)),
                                   index_seconds=float(doc.get("index_build_seconds", 0.0)),
                                   peak_rss_mb=(float(doc["peak_rss_mb"])
                                                if doc.get("peak_rss_mb") is not None else None))
    metrics["raw_records"] = str(raw_path)
    return metrics


def _wrap_prompt_family(engine: Any, family: str) -> Any:
    """Non-native candidates get the same grounded instruction contract (quote-support
    or abstain) so the measured comparison is about the model, not the harness; their
    citations are still machine-verified the same way. OCC-RAG and Pleias-RAG use
    their own native structural formats handled in answer.py."""
    if family in ("granite-chat",):
        engine.prompt_family = family
        original_assemble = engine.assemble_prompt

        def assemble(question: str, passages: list[dict[str, Any]]) -> dict[str, Any]:
            assembled = original_assemble(question, passages)
            sources = "\n\n".join(f"[{p['source_id']}] {p['text']}" for p in assembled["included"])
            prompt = (
                "Answer ONLY from the numbered sources below. Support each claim by quoting the "
                "exact source sentence in a <ref name=\"N\">quoted text</ref> tag, where N is the "
                "source number. If the sources do not contain the answer, reply exactly: "
                "I cannot find this in the provided documents.\n\n"
                f"Question: {question}\n\nSources:\n{sources}\n\nAnswer:")
            return {**assembled, "prompt": prompt}

        # the closure above captures original_assemble — the binding MUST stay alive
        # (a del here empties the closure cell and the first ask dies with
        # NameError: cannot access free variable; caught by the granite bench run)
        engine.assemble_prompt = assemble
        return engine
    return engine
