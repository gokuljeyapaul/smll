"""The pinned NLI cross-encoder — a PRODUCT guard for the constrained answer
mode (I161) and the bench's meaning-metric judge (dual use, one pinned role).

Product use (the extract-then-rewrite contract, issue #161): quote-then-compose
step 2 asks the model to RESTATE one selected sentence in one short sentence;
a restatement that leaves its source's meaning is an invention and must never
be displayed — measured, not guessed (the 2026-12-10 probe: the pinned model
restated an irrelevant printer sentence as "The CEO's favourite colour is
red." — a hallucinated fact). `entailed(premise, hypothesis)` checks the
restatement against exactly the sentence it claims to restate: premise = the
selected source sentence, hypothesis = the restated text (raw — restatements
are full propositions; fragment restatements were measured entailed too, and
exact copies skip the check: identity implies entailment). The same probe
measured the check passing true paraphrases ("Flights must be booked in the
economy cabin." restating "All flights must be booked in economy class." ->
entailment 0.992) and rejecting invented facts (-> neutral 0.000, a wrong
number -> contradiction 0.001).

Bench use: scripts/nli_answer_metric.py judges answer sentences against gold
facts with this same pinned, sha256-verified model — the meaning-based answer
metric (calibrated before trust; see tests/nli_answer_controls.py).

Loading is lazy and process-cached; every artifact is sha256+size verified
against scripts/model_manifest.json (roles.nli_answer_metric), local files
only, fail-closed: a missing or mismatching artifact raises, and the constrained
answer mode degrades to the previous safe stage with a visible reason — an
answer is never displayed unverified.
"""
from __future__ import annotations

import hashlib
import pathlib
import re
from typing import Any

_CACHED: dict[str, Any] = {}
_BYPASS = False  # tests may bypass the model load with a seeded verdict


def _bypass(enabled: bool) -> None:
    """Test seam: replace the real judge with a seeded verdict (never used by
    the product paths outside tests)."""
    global _BYPASS
    _CACHED.clear()
    _BYPASS = enabled


def _sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class EntailmentChecker:
    """The pinned DeBERTa-v3-base NLI cross-encoder (roles.nli_answer_metric)."""

    def __init__(self, entry: dict[str, Any], models_dir: pathlib.Path) -> None:
        base = models_dir / str(entry["repo"]).split("/")[-1]
        for f in entry["files"]:
            p = base / f["path"]
            if not p.is_file():
                raise RuntimeError(f"nli artifact missing: {p} "
                                   "(scripts/setup.sh fetches and verifies it)")
            if p.stat().st_size != int(f["size_bytes"]) or _sha256(p) != f["sha256"]:
                raise RuntimeError(f"nli artifact FAILED verification: {p}")
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.tok = AutoTokenizer.from_pretrained(str(base), local_files_only=True)
        model = AutoModelForSequenceClassification.from_pretrained(str(base), local_files_only=True)
        model.eval()
        self.model = model
        import torch

        self._torch = torch
        id2label = {int(k): v for k, v in (model.config.id2label or {}).items()}
        self.entail_idx = [i for i, v in id2label.items() if v == "entailment"][0]

    def entailed(self, premise: str, hypothesis: str) -> bool:
        """True iff the NLI cross-encoder's argmax label is entailment for the
        (premise, hypothesis) pair. One pair, one forward pass (the product
        checks one restatement at a time; the bench batches)."""
        with self._torch.no_grad():
            enc = self.tok(premise, hypothesis, padding=True, truncation=True,
                           max_length=500, return_tensors="pt")
            logits = self.model(**enc).logits
            return int(logits.argmax(dim=1).item()) == self.entail_idx


def _checker() -> EntailmentChecker:
    if "nli" not in _CACHED:
        from folderchat.config import load_manifest, models_dir

        manifest = load_manifest()
        entry = (manifest.get("roles") or {}).get("nli_answer_metric")
        if not entry:
            raise RuntimeError("the manifest pins no roles.nli_answer_metric "
                               "(the constrained answer mode's faithfulness guard)")
        checker: EntailmentChecker = EntailmentChecker(entry, pathlib.Path(models_dir()))
        _CACHED["nli"] = checker
    found = _CACHED["nli"]
    assert isinstance(found, EntailmentChecker)
    return found


def entailed(premise: str, hypothesis: str) -> bool:
    """The product-side faithfulness check. Fail-closed: a judge that cannot
    load raises, and the caller (the constrained answer mode) degrades to the
    previous safe stage with a visible reason. Test seam (_BYPASS): a seeded
    verdict — a bool, or a list consumed in order (one per restatement)."""
    if _BYPASS:
        verdict = _CACHED.get("verdict", True)
        if isinstance(verdict, list):
            return bool(verdict.pop(0)) if verdict else True
        return bool(verdict)
    return _checker().entailed(premise, hypothesis)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def restatement_is_faithful(source_sentence: str, restated: str) -> bool:
    """The extract-then-rewrite contract: an exact copy is trivially faithful
    (identity implies entailment — and it is the common measured case); any
    other restatement must be ENTAILED by the sentence it claims to restate."""
    if _norm(restated) == _norm(source_sentence):
        return True
    return entailed(source_sentence, restated)
