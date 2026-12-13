"""The pinned NLI cross-encoder (roles.nli_faithfulness: DeBERTa-v3-base
MNLI+FEVER+ANLI, fp16 ONNX, every artifact sha256-verified at load, fail-closed).

Two users, ONE implementation:
* measurement - scripts/nli_faithfulness.py scores recorded bench outputs
  (the I158 meaning-based faithfulness metric; per-message premises);
* the product's extract-then-rewrite guard (issue #160) - EntailmentGuard
  refuses a rewritten summary sentence that the sentences it cites do not
  entail, so the model's rephrasing can never add a claim.

Moved here from scripts/nli_faithfulness.py for #160 (the script imports it
back unchanged): before #160 the product never ran the judge. Disclosed in the
I160 evidence: the guard and the faithfulness metric share this judge, so the
rewrite engine's NLI score is high partly by construction; the lexical metric
stays recorded beside it as the secondary.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any

import numpy as np
import onnxruntime as ort  # type: ignore[import-untyped]
from tokenizers import Tokenizer

MAX_PAIR_TOKENS = 500  # the DeBERTa context (512) with headroom
PREMISE_TAIL_CHARS = 2200  # keep the premise's tail (quoted history is recent)
BATCH = 8


def _sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class NliJudge:
    """The pinned, sha256-verified NLI cross-encoder. Fail-closed: any missing
    or mismatching artifact refuses to load (never a silent degraded judge)."""

    def __init__(self, models_dir: pathlib.Path, manifest_path: pathlib.Path) -> None:
        entry = json.loads(manifest_path.read_text(encoding="utf-8"))[
            "roles"]["nli_faithfulness"]
        mdir = models_dir
        artifacts = {entry["file"]: (entry["sha256"], entry["size_bytes"])}
        for fname, sub in (entry.get("files") or {}).items():
            artifacts[fname] = (sub["sha256"], sub["size_bytes"])
        for fname, (sha, size) in artifacts.items():
            p = mdir / fname
            if not p.is_file():
                raise RuntimeError(f"nli_faithfulness artifact missing: {p} "
                                   f"(run scripts/setup.sh / fetch_model.py)")
            if p.stat().st_size != size or _sha256(p) != sha:
                raise RuntimeError(f"nli_faithfulness artifact FAILED verification: {p} "
                                   f"(want sha256 {sha}, size {size})")
        self.entry = entry
        config = json.loads((mdir / "config.json").read_text(encoding="utf-8"))
        id2label = {int(k): v for k, v in config["id2label"].items()}
        if "entailment" not in id2label.values():
            raise RuntimeError(f"the pinned NLI config has no entailment label: {id2label}")
        self.entail_idx = [i for i, v in id2label.items() if v == "entailment"][0]
        self.labels = {i: v for i, v in id2label.items()}
        self.tok = Tokenizer.from_file(str(mdir / "tokenizer.json"))
        self.sess = ort.InferenceSession(
            str(mdir / entry["file"]), providers=["CPUExecutionProvider"])
        self.input_names = [i.name for i in self.sess.get_inputs()]

    def _encode_pair(self, premise: str, hypothesis: str) -> tuple[list[int], list[int]]:
        enc = self.tok.encode(premise[-PREMISE_TAIL_CHARS:] if len(premise) > PREMISE_TAIL_CHARS
                              else premise, hypothesis)
        ids, mask = list(enc.ids), list(enc.attention_mask)
        if len(ids) > MAX_PAIR_TOKENS:
            # keep [CLS] + the tail of the pair (the premise head yields first;
            # the hypothesis lives at the tail and is never cut)
            ids = [ids[0]] + ids[-(MAX_PAIR_TOKENS - 1):]
            mask = [1] * len(ids)
        return ids, mask

    def entailed_batch(self, premise: str, hypotheses: list[str]) -> list[tuple[bool, dict[str, Any]]]:
        """Score (premise, h) pairs in batches; returns (entailed, per-pair label)."""
        out: list[tuple[bool, dict[str, Any]]] = []
        for i in range(0, len(hypotheses), BATCH):
            chunk = hypotheses[i:i + BATCH]
            pairs = [self._encode_pair(premise, h) for h in chunk]
            width = max(len(ids) for ids, _ in pairs)
            ids_arr = np.zeros((len(pairs), width), dtype=np.int64)
            mask_arr = np.zeros((len(pairs), width), dtype=np.int64)
            for r, (ids, mask) in enumerate(pairs):
                ids_arr[r, :len(ids)] = ids
                mask_arr[r, :len(mask)] = mask
            feeds = {self.input_names[0]: ids_arr, self.input_names[1]: mask_arr}
            logits = self.sess.run(None, feeds)[0]
            winners = np.argmax(logits, axis=1)
            for r, w in enumerate(winners.tolist()):
                probs = np.exp(logits[r].astype(np.float64) - logits[r].max())
                probs = probs / probs.sum()
                out.append((w == self.entail_idx,
                            {"label": self.labels[w], "entailment_p": round(float(probs[self.entail_idx]), 4)}))
        return out

    def entailment_rate(self, premise: str, hypotheses: list[str]) -> tuple[float, int, int]:
        if not hypotheses:
            return 0.0, 0, 0
        results = self.entailed_batch(premise, hypotheses)
        entailed = sum(1 for e, _ in results if e)
        return entailed / len(hypotheses), entailed, len(hypotheses)

    def entailment_rate_messages(self, messages: list[str],
                                 hypotheses: list[str]) -> tuple[float, int, int]:
        """The thread-faithfulness scoring path: a sentence is supported when
        ANY SINGLE message entails it (the max over per-message verdicts).

        Why per-message and not the concatenated thread: measured on the real
        fixtures (2026-12-09, the af0001 probe), the pinned judge flips a
        VERBATIM QUOTE of message 1 from entailment (p=0.81 against the
        two-message premise) to contradiction (p=0.0006) the moment the
        premise concatenates a third speaker+date block - multi-speaker
        concatenation is outside the single-claim envelope the seeded
        calibration controls live in, and it depresses faithful output for
        every engine alike. Per-message premises keep every pair inside the
        calibrated envelope; a sentence quoting any part of the thread is
        judged against exactly that message."""
        if not hypotheses:
            return 0.0, 0, 0
        msgs = [m for m in messages if m and m.strip()]
        if not msgs:
            return 0.0, 0, len(hypotheses)
        supported = [False] * len(hypotheses)
        for m in msgs:
            results = self.entailed_batch(m, hypotheses)
            for i, (entailed, _) in enumerate(results):
                supported[i] = supported[i] or entailed
        n_entailed = sum(supported)
        return n_entailed / len(hypotheses), n_entailed, len(hypotheses)



class EntailmentGuard:
    """#160's product guard: a rewritten sentence passes only when the cited
    source sentences entail it - any single cited sentence, or all of them
    together (a compression may merge two cited facts). Fail-closed: the judge
    refuses to load on any artifact mismatch, and the engine then ships the
    baseline with a visible flag."""

    def __init__(self, judge: NliJudge) -> None:
        self.judge = judge

    @classmethod
    def from_manifest(cls) -> EntailmentGuard:
        from inboxpilot.config import manifest_path, model_dir

        return cls(NliJudge(model_dir(), manifest_path()))

    def supports(self, premises: list[str], hypothesis: str) -> bool:
        candidates = list(premises)
        if len(premises) > 1:
            candidates.append(" ".join(premises))
        for premise in candidates:
            (entailed, _), = self.judge.entailed_batch(premise, [hypothesis])
            if entailed:
                return True
        return False


def describe(judge: NliJudge) -> dict[str, Any]:
    """The pinned judge's identity, for evidence records."""
    return {k: judge.entry.get(k) for k in ("repo", "revision", "file", "sha256")}
