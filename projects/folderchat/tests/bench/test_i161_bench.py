"""I161 (bench): the answer-selection re-bench under the constrained answer mode
(quote-then-compose) + the meaning-based (NLI) metric, for every ship-eligible
candidate and the baseline, on the same fixed stratified subset as S0 (a fair
fight, comparable ids), plus the granite host-bench-only row rescored from its
committed S0 capture. Building host only (FOLDERCHAT_RUN_BENCH=1).

Flow per candidate: run_answer_eval (the CONSTRAINED answer mode for the SLMs —
engine.ask now runs quote-then-compose; the baseline re-runs its deterministic
passages path, now recording the shown passages for the metric's citation
check) -> the NLI judge scores each raw capture (scripts/nli_answer_metric.py
--record; the judge must have passed its calibration first) -> the metrics are
recomputed from the annotated raw (answer_meaning_correct, the primary; token
F1 kept as the recorded secondary).
"""
import json
import os
import pathlib
import shutil

import pytest

EVAL_OUT = pathlib.Path("docs/evidence/I161/eval")
S0_EVAL = pathlib.Path("docs/evidence/S0/eval")
REBENCHED = ["bm25-top-passage", "pleias-rag-1b", "pleias-rag-350m", "occ-rag-1.7b"]
CANDIDATES = REBENCHED + ["granite-4.0-micro"]
SUBSET = {"answerable": 10, "unanswerable": 10, "injection": 3, "seed": 20261127}


def _model_path(name):
    manifest_path = pathlib.Path(os.environ.get(
        "FOLDERCHAT_MANIFEST",
        pathlib.Path(__file__).resolve().parents[2] / "scripts" / "model_manifest.json"))
    models_dir = pathlib.Path(os.environ.get(
        "FOLDERCHAT_MODEL_DIR",
        pathlib.Path(__file__).resolve().parents[2] / ".cache" / "models"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = manifest["candidates"][name]
    if entry.get("kind") == "baseline":
        return None
    patch = entry.get("patch")
    patched = models_dir / patch["output_file"] if patch else None
    if patched is not None and patched.is_file():
        return patched
    p = models_dir / entry["file"]
    if not p.is_file():
        pytest.skip(f"candidate {name} not fetched: {p}")
    return p


@pytest.mark.parametrize("candidate", REBENCHED)
def test_i161_candidate_eval(candidate, data_dir, corpus_path, qa_lines):
    """Run the constrained-mode answer eval for one candidate (or the baseline)
    and record its raw capture + first-pass metrics under I161's evidence dir."""
    if os.environ.get("FOLDERCHAT_RUN_BENCH") != "1":
        pytest.skip("I161 answer bench runs on the building host only")
    from folderchat.eval_answers import run_answer_eval

    EVAL_OUT.mkdir(parents=True, exist_ok=True)
    metrics = run_answer_eval(candidate, qa_lines, data_dir=data_dir, corpus=str(corpus_path),
                              model_path=_model_path(candidate), subset_spec=SUBSET,
                              raw_out=EVAL_OUT / "raw")
    (EVAL_OUT / f"answers_{candidate}.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print(f"{candidate}: token_f1={metrics['answer_f1']:.3f} "
          f"cite_prec={metrics['citation_precision']:.3f} "
          f"abstain_f1={metrics['abstention_f1']:.3f}")


def test_i161_nli_score_and_rescore():
    """Score every re-benched raw capture with the calibrated NLI judge and
    recompute the metrics from the annotated records: answer_meaning_correct
    must be present (not None) for every candidate — a record the judge never
    scored is NOT a scored bench."""
    if os.environ.get("FOLDERCHAT_RUN_BENCH") != "1":
        pytest.skip("I161 answer bench runs on the building host only")
    import sys

    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "scripts"))
    from nli_answer_metric import NliJudge, score_record_file

    calibration = json.loads(
        (pathlib.Path(__file__).resolve().parents[2]
         / "docs" / "evidence" / "I161" / "nli-calibration.json").read_text(encoding="utf-8"))
    assert calibration["fit_for_use"], "the NLI judge must pass its calibration before scoring"
    judge = NliJudge()
    from folderchat.eval_answers import rescore_from_raw

    for cand in REBENCHED:
        raw = EVAL_OUT / "raw" / f"{cand}.json"
        assert raw.is_file(), f"missing raw capture for {cand} (run the candidate eval first)"
        score_record_file(raw, judge)
        metrics = rescore_from_raw(cand, raw)
        assert metrics["nli_scored"] is True, f"{cand}: the NLI scoring did not cover every record"
        assert metrics["answer_meaning_correct"] is not None
        (EVAL_OUT / f"answers_{cand}.json").write_text(json.dumps(metrics, indent=2) + "\n")
        print(f"{cand}: meaning_correct={metrics['answer_meaning_correct']} "
              f"token_f1={metrics['answer_f1']:.3f}")


def test_i161_granite_rescored_from_its_s0_capture():
    """granite-4.0-micro is host-bench-only (over the D1 ship limit) and can
    never ship; its row in the I161 record is its committed S0 FREE-path
    generations, rescored under the I161 meaning metric — disclosed as such,
    never re-generated."""
    if os.environ.get("FOLDERCHAT_RUN_BENCH") != "1":
        pytest.skip("I161 answer bench runs on the building host only")
    import sys

    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "scripts"))
    from nli_answer_metric import NliJudge, score_record_file

    EVAL_OUT.mkdir(parents=True, exist_ok=True)
    src = S0_EVAL / "raw" / "granite-4.0-micro.json"
    dst = EVAL_OUT / "raw" / "granite-4.0-micro.json"
    shutil.copyfile(src, dst)
    score_record_file(dst, NliJudge())
    from folderchat.eval_answers import rescore_from_raw

    metrics = rescore_from_raw("granite-4.0-micro", dst)
    metrics["record_note"] = ("host-bench-only (over the D1 ship limit); the S0 free-path "
                               "generations rescored under the I161 meaning metric — not "
                               "re-generated under the constrained mode")
    assert metrics["answer_meaning_correct"] is not None
    (EVAL_OUT / "answers_granite-4.0-micro.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print(f"granite (S0 free-path rescore): meaning={metrics['answer_meaning_correct']}")


def test_i161_ship_rule_applied_and_consistent():
    """The committed I161 ship-rule verdict matches what the recorded numbers
    actually say, the saturation alarm on the deciding metric is recorded, and
    the manifest carries the verdict (default_mode + the winning candidate
    promoted when one passed) — applied by machine, never by hand."""
    if os.environ.get("FOLDERCHAT_RUN_BENCH") != "1":
        pytest.skip("ship-rule check runs on the building host only")
    verdict = json.loads((EVAL_OUT / "ship_rule.json").read_text(encoding="utf-8"))
    per = {c: json.loads((EVAL_OUT / f"answers_{c}.json").read_text(encoding="utf-8"))
           for c in CANDIDATES}
    baseline = per["bm25-top-passage"]["answer_meaning_correct"]
    assert baseline is not None, "the baseline must be scored under the meaning metric"
    # the saturation alarm: a deciding metric at >= 0.95 for ANY candidate
    # means the bench cannot discriminate — the verdict must record it and
    # must not flip a default on a saturated bench
    saturated = sorted(c for c, m in per.items()
                       if m["answer_meaning_correct"] is not None
                       and m["answer_meaning_correct"] >= 0.95)
    assert verdict["saturation"]["saturated"] == saturated
    eligible = []
    for c, m in per.items():
        if c in ("bm25-top-passage", "granite-4.0-micro"):
            continue  # the baseline is the bar; granite is over the D1 ship limit
        if m["answer_meaning_correct"] is None:
            continue
        passes = (m["citation_precision"] >= 0.95
                 and m["abstention_f1"] >= 0.80
                 and m["answer_meaning_correct"] >= baseline + 0.10)
        if passes:
            eligible.append(c)
        if c == verdict.get("default_answer_candidate"):
            assert passes, f"{c} recorded as default but fails the ship rule"
    if saturated:
        assert not eligible or verdict.get("default_answer_candidate") is None, \
            "a saturated deciding metric may not decide a default"
    if verdict.get("default_mode") == "slm":
        assert verdict.get("default_answer_candidate") in eligible
    else:
        assert not eligible or verdict.get("default_answer_candidate") is None
    manifest_path = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "model_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["default_mode"] == verdict["default_mode"], \
        f"manifest default_mode={manifest['default_mode']} does not match the recorded verdict"
    winner = verdict.get("default_answer_candidate")
    if winner:
        assert manifest["roles"]["answer"].get("file") == manifest["candidates"][winner]["file"]
    print(f"I161 ship rule: default_mode={verdict['default_mode']} "
          f"default={verdict.get('default_answer_candidate')} saturation={saturated or 'none'}")
