"""The optional retrieval reranker (issue #161 fix 4): a small local cross-encoder
over the top 20 fused hits.

The hook is DORMANT BY DESIGN: retrieve() consults the model manifest, and the
manifest carries a roles.reranker entry ONLY when the I161 bench's machine rule
measured the reranker BETTER than the shipped hybrid path (recall@8 not worse,
MRR strictly better, gold-span surfacing not worse — on every enabled language's
own fixture set, with the refused language's recall not worse; latency
recorded). scripts/run_i161_reranker_bench.py applies that verdict to the
manifest by machine; nothing here flips anything on its own.

Fail-closed: a reranker that cannot be loaded degrades to the un-reranked
fused order (the previous safe stage) with a stderr warning — retrieval must
never die for an optional enhancement. The pinned artifacts are sha256-
verified at load exactly like every other role (scripts/model_manifest.json).
"""
from __future__ import annotations

import re
import sys
from typing import Any

_POOL = 20  # the measured shape: rerank over the top 20 fused hits
_MAX_PAIR_TOKENS = 512
_CACHED: dict[str, _CrossEncoder] = {}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


class _CrossEncoder:
    """A pinned, sha256-verified cross-encoder scoring (query, passage) pairs."""

    def __init__(self, entry: dict[str, Any], models_dir: Any) -> None:
        import hashlib
        import pathlib

        base = pathlib.Path(models_dir) / str(entry["repo"]).split("/")[-1]
        h = hashlib.sha256()
        for f in entry["files"]:
            p = base / f["path"]
            if not p.is_file() or p.stat().st_size != int(f["size_bytes"]):
                raise RuntimeError(f"reranker artifact missing/size-mismatch: {p}")
            hh = hashlib.sha256()
            with p.open("rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    hh.update(block)
            if hh.hexdigest() != f["sha256"]:
                raise RuntimeError(f"reranker artifact FAILED sha256 verification: {p}")
            del h
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self.tok = AutoTokenizer.from_pretrained(str(base), local_files_only=True)
        model = AutoModelForSequenceClassification.from_pretrained(str(base), local_files_only=True)
        model.eval()
        self.model = model
        import torch

        self._torch = torch

    def score(self, query: str, passages: list[str]) -> list[float]:
        """A monotone relevance score per passage (the ranking is what matters)."""
        if not passages:
            return []
        with self._torch.no_grad():
            enc = self.tok([query] * len(passages), passages, padding=True,
                           truncation=True, max_length=_MAX_PAIR_TOKENS, return_tensors="pt")
            logits = self.model(**enc).logits
            if logits.shape[-1] == 1:
                return [float(v) for v in logits.squeeze(-1).tolist()]
            return [float(v) for v in logits[..., -1].tolist()]


def load_reranker(entry: dict[str, Any], models_dir: Any) -> _CrossEncoder:
    key = str(entry.get("repo"))
    if key not in _CACHED:
        scorer: _CrossEncoder = _CrossEncoder(entry, models_dir)
        _CACHED[key] = scorer
    return _CACHED[key]  # noqa: RET504


def rerank_hook(question: str, ranked: list[dict[str, Any]], k: int,
                manifest: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The retrieve() hook: when the manifest pins a reranker role, rerank the
    top fused hits (pool 20) and keep the best k. No pinned role -> the ranked
    order is returned untouched (the dormant default). A load failure degrades
    to the un-reranked order with a warning (fail closed to the safe stage)."""
    entry = (manifest or {}).get("roles", {}).get("reranker")
    if not entry or len(ranked) <= k:
        return ranked
    pool = ranked[: max(_POOL, k)]
    try:
        from folderchat.config import models_dir

        scorer = load_reranker(entry, models_dir())
        scores = scorer.score(_norm(question), [_norm(p.get("text", "")) for p in pool])
    except Exception as e:  # noqa: BLE001 — fail closed to the un-reranked order
        print(f"rerank: reranker unavailable, using the fused order ({type(e).__name__}: {e})",
              file=sys.stderr)
        return ranked[:k]
    order = sorted(range(len(pool)), key=lambda i: -scores[i])
    return [pool[i] for i in order[:k]]
