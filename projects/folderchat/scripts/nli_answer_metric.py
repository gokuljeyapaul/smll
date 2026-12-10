#!/usr/bin/env python3
"""The I161 meaning-based answer-metric judge (MEASUREMENT-SIDE ONLY; the
shipped product never scores itself).

Issue #161 fix 2: answer correctness as token-F1/exact-match against a short
gold span marks a correct paraphrase wrong (S0 measured the citation-native
1B at answer F1 0.033 while its answers contained and cited the gold fact).
This module judges MEANING: the pinned NLI cross-encoder
(roles.nli_answer_metric in scripts/model_manifest.json — a DeBERTa-v3-base
trained on MNLI+FEVER+ANLI, fp16 safetensors, every artifact sha256-verified
at load, fail-closed; the SAME pinned role as the product's step-2
faithfulness guard, src/folderchat/nli.py) checks whether each answer
sentence ENTAILS
the gold answer's facts.

DIRECTION (measured, not guessed): premise = ONE answer sentence, hypothesis =
a gold fact. "The answer sentence entails the gold" = the answer states at
least what the gold says, however worded — the direction that rewards a
correct paraphrase and rejects a wrong number. The reverse direction (gold
entails the answer) would punish any answer stating more than the minimal
gold and would fail the extractive baseline's by-construction quotes on the
real-data floor, so it is not the answer-correctness relation.

PER-SENTENCE PREMISES (the I158 lesson, held here too): each answer sentence
is judged on its own — never a concatenated multi-sentence premise, which
takes the judge outside the single-claim envelope its calibration lives in.

GOLD FACTS: multihop golds are ", and "-joined conjunctions of the fixture's
authoring convention (scripts/gen_fixtures.py MULTIHOP); a question's answer
is meaning-correct only when EVERY gold fact is entailed by some CITED
answer sentence (partial answers score 0 at question level, the exact-match
tradition; per-fact detail is recorded for diagnostics).

HYPOTHESIS CONSTRUCTION (measured, not guessed — the probe, 2026-12-10, over
the seeded controls + the real-data floor): the gold answers are often bare
fragments ("economy class", "the long-haul fleet"), and a bare-NP hypothesis
sits outside the single-proposition envelope a DeBERTa-class NLI judge was
calibrated in — measured, the raw-gold hypothesis scored faithful 16/20
(0.80) and the floor 10/12 (0.833), NOT fit for use. Hypothesis templates
were probed as the fix and the winner applies to EVERY fact of EVERY engine
uniformly:  "In answer to the question, it is {gold}."  — faithful 20/20,
planted 12/12 rejected, real-data floor 12/12. The probed losers are recorded
here honestly: the raw gold (0.80 / 10-of-12), "The answer is: {gold}"
(fragment misses), "The answer to the question is: {gold}" (floor 11/12),
question-fused shapes (floor 5-9 of 12 — a question inside the hypothesis is
a second claim and reads worse, the per-passage lesson again).

CITATION-VERIFIED CHECK (the issue's own wording): the entailing sentence
must carry a verified citation in its engine's own contract — for an SLM
answer, a post-verifier [n] display marker (folderchat.answer.uncited_
sentences); for the extractive baseline, the sentence must be a verbatim
substring of one of its shown passages (its by-construction citation). Both
checks are computed from the recorded raw bench captures.

CALIBRATION BEFORE TRUST (the issue's own rule): `--calibrate` scores the
seeded controls in tests/nli_answer_controls.py — faithful paraphrases of the
fixture world's gold answers must be entailed at >= 0.9 and planted wrong
facts rejected at >= 0.9 — plus the REAL-DATA FLOOR: the extractive
baseline's committed raw records (the actual distribution the metric will
score: real key sentences vs their real golds, containment cases) must be
entailed at >= 0.9. Any bar missed -> the judge is NOT fit for use, exit 1,
and no bench may be scored with it.

Record scoring (`--record PATH`): reads a bench raw capture (docs/evidence/
<slice>/eval/raw/<candidate>.json), scores every recorded answer sentence
against its question's gold facts, and writes the per-record annotation under
"nli" (checkpointed: per-question results stage to a .nli.staging.json beside
the record and resume without re-scoring done ids). The engines' own outputs
are never re-asked — the scorer reads the raw rows the bench recorded at
measurement time.
"""
from __future__ import annotations

import os
import pathlib
import sys

os.environ.setdefault("HF_HUB_OFFLINE", "1")  # read at huggingface_hub import time

import hashlib  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tests"))

MODELS_DIR = ROOT / ".cache" / "models"
MANIFEST_PATH = HERE / "model_manifest.json"
ROLE = "nli_answer_metric"  # a product role (roles.*) since the faithfulness guard; the
                             # bench_roles fallback keeps older trees working
BATCH = 16
MAX_PAIR_TOKENS = 500  # the DeBERTa context (512) with headroom
CALIBRATION_PASS_BAR = 0.90
HYPOTHESIS_TEMPLATE = "In answer to the question, it is {gold}."

_FACT_SPLIT = re.compile(r",\s+and\s+|;\s+")


def hypothesis_for(fact: str) -> str:
    """The measured hypothesis construction (see the module docstring): the
    template applies to every fact of every engine uniformly."""
    return HYPOTHESIS_TEMPLATE.format(gold=fact)


def gold_facts(gold_answer: str) -> list[str]:
    """The gold's conjunctive facts (the fixture's ", and "-joined multihop
    convention; single-fact golds stay whole)."""
    return [f.strip() for f in _FACT_SPLIT.split(gold_answer or "") if f.strip()]


def _sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class NliJudge:
    """The pinned, sha256-verified NLI cross-encoder. Fail-closed: any missing
    or mismatching artifact refuses to load (never a silent degraded judge)."""

    def __init__(self, models_dir: pathlib.Path | None = None,
                 manifest_path: pathlib.Path | None = None) -> None:
        manifest = json.loads((manifest_path or MANIFEST_PATH).read_text(encoding="utf-8"))
        entry = (manifest.get("roles") or {}).get(ROLE) \
            or (manifest.get("bench_roles") or {})[ROLE]
        mdir = models_dir or MODELS_DIR
        base = mdir / entry["repo"].split("/")[-1]
        for f in entry["files"]:
            p = base / f["path"]
            if not p.is_file():
                raise RuntimeError(f"{ROLE} artifact missing: {p} "
                                   f"(scripts/fetch_model.py --bench-role {ROLE})")
            if p.stat().st_size != int(f["size_bytes"]) or _sha256(p) != f["sha256"]:
                raise RuntimeError(f"{ROLE} artifact FAILED verification: {p} "
                                   f"(want sha256 {f['sha256']}, size {f['size_bytes']})")
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.dir = base
        self.entry = entry
        self.tok = AutoTokenizer.from_pretrained(str(base), local_files_only=True)
        model = AutoModelForSequenceClassification.from_pretrained(str(base), local_files_only=True)
        model.eval()
        self.model = model
        self._torch = torch
        id2label = {int(k): v for k, v in (self.model.config.id2label or {}).items()}
        if "entailment" not in id2label.values():
            raise RuntimeError(f"the pinned NLI config has no entailment label: {id2label}")
        self.entail_idx = [i for i, v in id2label.items() if v == "entailment"][0]
        self.id2label = id2label

    def entail_batch(self, pairs: list[tuple[str, str]]) -> list[dict]:
        """Score (premise, hypothesis) pairs; one dict per pair: entailed,
        label, entailment_p."""
        out: list[dict] = []
        with self._torch.no_grad():
            for i in range(0, len(pairs), BATCH):
                chunk = pairs[i:i + BATCH]
                enc = self.tok([p for p, _ in chunk], [h for _, h in chunk],
                               padding=True, truncation=True,
                               max_length=MAX_PAIR_TOKENS, return_tensors="pt")
                logits = self.model(**enc).logits
                winners = logits.argmax(dim=1).tolist()
                probs = self._torch.softmax(logits, dim=1)
                for r, w in enumerate(winners):
                    out.append({
                        "entailed": w == self.entail_idx,
                        "label": str(self.id2label.get(w, w)),
                        "entailment_p": round(float(probs[r][self.entail_idx]), 4),
                    })
        return out

    def entailment_rate(self, pairs: list[tuple[str, str]]) -> tuple[float, int, int]:
        if not pairs:
            return 0.0, 0, 0
        res = self.entail_batch(pairs)
        ent = sum(1 for r in res if r["entailed"])
        return ent / len(pairs), ent, len(pairs)


# ------------------------------------------------------------------ controls
def _controls() -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    from nli_answer_controls import CONTROLS

    faithful = [(p, h) for p, h, kind in CONTROLS if kind == "faithful"]
    planted = [(p, h) for p, h, kind in CONTROLS if kind == "planted"]
    return faithful, planted


def _real_data_floor_pairs() -> list[tuple[str, str]]:
    """The real-distribution floor: the extractive baseline's COMMITTED raw
    records (the bench subset), each gold-containing key sentence vs its gold —
    the exact shapes the metric will score for the baseline."""
    raw = ROOT / "docs" / "evidence" / "S0" / "eval" / "raw" / "bm25-top-passage.json"
    doc = json.loads(raw.read_text(encoding="utf-8"))
    norm = lambda s: re.sub(r"\s+", " ", s or "").strip().lower()  # noqa: E731
    pairs: list[tuple[str, str]] = []
    for rec in doc["records"]:
        if rec.get("type") not in ("answerable", "multihop") or rec.get("not_found"):
            continue
        gold = norm(rec.get("gold_answer", ""))
        if not gold:
            continue
        for sent in re.split(r"(?<=[.!?])\s+", rec.get("answer_text", "")):
            if gold in norm(sent):
                pairs.append((sent.strip(), hypothesis_for(rec.get("gold_answer", ""))))
    return pairs


def calibrate(judge: NliJudge | None = None) -> dict:
    judge = judge or NliJudge()
    faithful, planted = _controls()
    faithful = [(p_, hypothesis_for(h)) for p_, h in faithful]
    planted = [(p_, hypothesis_for(h)) for p_, h in planted]
    floor_pairs = [(p_, hypothesis_for(h)) for p_, h in _real_data_floor_pairs()]
    fr, fe, ft = judge.entailment_rate(faithful)
    pr, pe, pt = judge.entailment_rate(planted)
    dr, de, dt = judge.entailment_rate(floor_pairs)
    doc = {
        "role": ROLE,
        "repo": judge.entry["repo"],
        "revision": judge.entry["revision"],
        "bars": {"faithful_entailed_min": CALIBRATION_PASS_BAR,
                 "planted_rejected_min": CALIBRATION_PASS_BAR,
                 "real_data_floor_entailed_min": CALIBRATION_PASS_BAR},
        "faithful_controls": {"entailed": fe, "total": ft, "rate": round(fr, 4)},
        "planted_controls": {"rejected": pt - pe, "total": pt, "rate": round((pt - pe) / pt, 4)
                             if pt else None},
        "real_data_floor": {"entailed": de, "total": dt, "rate": round(dr, 4)},
        "fit_for_use": bool(fr >= CALIBRATION_PASS_BAR
                            and (pt - pe) / max(1, pt) >= CALIBRATION_PASS_BAR
                            and dr >= CALIBRATION_PASS_BAR),
    }
    if dt == 0:
        doc["real_data_floor"] = {"entailed": 0, "total": 0, "rate": None}
        doc["fit_for_use"] = False
        doc["error"] = "no real-data floor pairs found (the committed baseline raw records changed?)"
    return doc


# ------------------------------------------------------------- record scoring
def _record_sentences(rec: dict) -> list[tuple[str, bool]]:
    """(sentence, citation-verified) per the engine's own contract, computed
    from the recorded raw capture — never re-asked."""
    if rec.get("type") not in ("answerable", "multihop") or rec.get("not_found"):
        return []
    if rec.get("prompt_family") == "baseline" or "passages_texts" in rec:
        # the extractive baseline: a key sentence counts as citation-verified
        # iff it is a verbatim (whitespace-normalized) substring of one of its
        # shown passages — its by-construction citation.
        norm = lambda s: re.sub(r"\s+", " ", s or "").strip().lower()  # noqa: E731
        passages = [norm(p) for p in rec.get("passages_texts") or []]
        out: list[tuple[str, bool]] = []
        for sent in re.split(r"(?<=[.!?])\s+", rec.get("answer_text", "")):
            s = sent.strip()
            if not s:
                continue
            out.append((s, any(norm(s) in p for p in passages)))
        return out
    # an SLM answer: the clean display text; a sentence is citation-verified
    # iff it carries a post-verifier [n] display marker (the same claim
    # segmentation the constrained mode's refusal check uses).
    from folderchat.answer import cited_sentence_flags

    return [(s, c) for s, c in cited_sentence_flags(rec.get("answer_text", ""))][:24]


def score_record_file(record_path: pathlib.Path, judge: NliJudge | None = None) -> dict:
    """Score one bench raw capture with the NLI judge; write the per-record
    'nli' annotations into it. Checkpointed per question."""
    record_path = pathlib.Path(record_path)
    doc = json.loads(record_path.read_text(encoding="utf-8"))
    judge = judge or NliJudge()
    staging = record_path.with_suffix(".nli.staging.json")
    done: dict[str, dict] = {}
    if staging.is_file():
        prev = json.loads(staging.read_text(encoding="utf-8"))
        if prev.get("record") == record_path.name:
            done = prev.get("per_question") or {}
    qa_by_id = {}
    qa_path = ROOT / "fixtures" / "qa.jsonl"
    for line in qa_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            e = json.loads(line)
            qa_by_id[e["id"]] = e
    for rec in doc["records"]:
        if rec["id"] in done:
            continue
        facts = gold_facts(str(rec.get("gold_answer", "")))
        sents = _record_sentences(rec)
        if not facts or not sents:
            done[rec["id"]] = {"facts": facts, "sentences": [], "correct": False,
                               "reason": "no-facts-or-no-sentences"}
            continue
        pairs = [(sent, hypothesis_for(fact)) for sent, _ in sents for fact in facts]
        results = judge.entail_batch(pairs)
        sent_rows = []
        fact_covered_cited = [False] * len(facts)
        fact_covered_any = [False] * len(facts)
        for si, (sent, cited) in enumerate(sents):
            entailed_facts = [fi for fi in range(len(facts))
                              if results[si * len(facts) + fi]["entailed"]]
            sent_rows.append({"text": sent[:200], "cited": cited,
                              "entails_facts": entailed_facts})
            for fi in entailed_facts:
                fact_covered_any[fi] = True
                if cited:
                    fact_covered_cited[fi] = True
        done[rec["id"]] = {
            "facts": facts,
            "sentences": sent_rows,
            "correct": bool(fact_covered_cited and all(fact_covered_cited)),
            "correct_uncited": bool(fact_covered_any and all(fact_covered_any)),
        }
        staging.write_text(json.dumps({"record": record_path.name, "per_question": done},
                                      indent=1) + "\n", encoding="utf-8")
    for rec in doc["records"]:
        rec["nli"] = done.get(rec["id"], {})
    doc["nli_scored_by"] = {
        "role": ROLE, "repo": judge.entry["repo"], "revision": judge.entry["revision"]}
    record_path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    if staging.is_file():
        staging.unlink()
    return doc


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--calibrate", action="store_true",
                   help="score the seeded controls + the real-data floor; exit 1 if unfit")
    ap.add_argument("--record", action="append", default=[],
                   help="score a bench raw capture (repeatable)")
    args = ap.parse_args(argv)
    rc = 0
    if args.calibrate:
        doc = calibrate()
        out = ROOT / "docs" / "evidence" / "I161" / "nli-calibration.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(doc, indent=1))
        print(f"-> {out}")
        if not doc["fit_for_use"]:
            print("nli_answer_metric: judge NOT fit for use (a calibration bar missed)",
                  file=sys.stderr)
            rc = 1
    if args.record:
        judge = NliJudge()
        for path in args.record:
            print(f"scoring {path}")
            score_record_file(pathlib.Path(path), judge)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
