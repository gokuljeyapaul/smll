#!/usr/bin/env python3
"""The I158 meaning-based faithfulness scorer (MEASUREMENT-SIDE ONLY; the
product never scores itself - the same rule as tests/evalkit.py).

Issue #158 fix 4: 'faithfulness' as lexical overlap marks a correct paraphrase
unfaithful (the SLM's drafts scored 0.30, its summaries 0.558 on the templated
split). This module judges MEANING: the pinned NLI cross-encoder
(roles.nli_faithfulness in scripts/model_manifest.json - a DeBERTa-v3-base
trained on MNLI+FEVER+ANLI, exported to fp16 ONNX; every artifact sha256-
verified at load, fail-closed) checks that each output sentence is ENTAILED by
the source thread's support text (bodies, subjects, sender names, dates - the
same support pool the lexical metric uses). A sentence counts as supported iff
entailment is the argmax label; the score is the entailed-sentence fraction.

PER-MESSAGE PREMISES (measured 2026-12-09, before any fair-split record was
scored): the judge is calibrated on single-claim premises, and a concatenated
multi-speaker thread premise takes it outside that envelope - a VERBATIM QUOTE
of a thread's first message read entailment p=0.81 against the two-message
premise and CONTRADICTION p=0.0006 against the same thread's three-message
premise. The scoring path therefore judges each output sentence against EACH
message separately (subject+sender+body+date, one premise per message) and
takes the max: a sentence is supported when any single message entails it.
The seed controls and the real-data floor (the extractive baseline's
by-construction verbatim summaries) both stay inside this envelope.

Premise budget: DeBERTa reads 512 tokens; a premise longer than the budget is
tail-truncated to fit (quoted replies carry the thread's history in the tail,
so recency is preserved); the hypothesis sentence is never truncated.

CALIBRATION BEFORE TRUST (the issue's own rule): `--calibrate` scores the
seeded controls in tests/nli_calibration_controls.py - faithful paraphrases of
committed fixture threads must be entailed at >= 0.9 and planted unsupported
facts must be rejected at >= 0.9, or the judge is NOT fit for use and exits 1.
The lexical metric stays in each record as the reported secondary.

Record scoring (`--record PATH --mbox PATH`): reads a bench record (the S1
summaries+actions shape or the S2 drafts shape), scores every recorded output
sentence against its thread's support text, and writes the results INTO the
record under "nli_faithfulness" (checkpointed: per-thread counts stage to a
.nli.staging.json beside the record and resume without re-scoring done
threads). The engines' own outputs are never re-asked - the scorer reads the
raw rows the bench recorded at measurement time.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import sys

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))

MODELS_DIR = ROOT / ".cache" / "models"
MANIFEST_PATH = HERE / "model_manifest.json"
MAX_PAIR_TOKENS = 500  # the DeBERTa context (512) with headroom
PREMISE_TAIL_CHARS = 2200  # keep the premise's tail (quoted history is recent)
BATCH = 8
CALIBRATION_PASS_BAR = 0.9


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
        entry = json.loads((manifest_path or MANIFEST_PATH).read_text(encoding="utf-8"))[
            "roles"]["nli_faithfulness"]
        mdir = models_dir or MODELS_DIR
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

    def _encode_pair(self, premise: str, hypothesis: str):
        enc = self.tok.encode(premise[-PREMISE_TAIL_CHARS:] if len(premise) > PREMISE_TAIL_CHARS
                              else premise, hypothesis)
        ids, mask = enc.ids, enc.attention_mask
        if len(ids) > MAX_PAIR_TOKENS:
            # keep [CLS] + the tail of the pair (the premise head yields first;
            # the hypothesis lives at the tail and is never cut)
            ids = [ids[0]] + ids[-(MAX_PAIR_TOKENS - 1):]
            mask = [1] * len(ids)
        return ids, mask

    def entailed_batch(self, premise: str, hypotheses: list[str]) -> list[tuple[bool, dict]]:
        """Score (premise, h) pairs in batches; returns (entailed, per-pair label)."""
        out: list[tuple[bool, dict]] = []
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
        entailed = sum(supported)
        return entailed / len(hypotheses), entailed, len(hypotheses)


def _thread_support_by_root(mbox_path: pathlib.Path) -> dict[str, str]:
    """root message-id -> the thread's support text (the evalkit pool: bodies,
    subjects, senders, dates - the same evidence the lexical metric reads).
    The CONCATENATED form - kept for the lexical metric and diagnostics only;
    the NLI scoring path uses _thread_support_messages_by_root (per-message
    premises stay inside the judge's calibrated single-claim envelope)."""
    from inboxpilot.mailparse import parse_mbox
    msgs = parse_mbox(mbox_path)
    by_root: dict[str, list] = {}
    for m in msgs:
        root = m.refs[0] if m.refs else m.message_id
        by_root.setdefault(root, []).append(m)
    support: dict[str, str] = {}
    for root, thread in by_root.items():
        parts: list[str] = []
        for m in thread:
            parts.append(m.subject or "")
            parts.append(m.sender or "")
            parts.append(m.body or "")
            parts.append(m.date or "")
        support[root] = "\n".join(parts)
    return support


def _thread_support_messages_by_root(mbox_path: pathlib.Path) -> dict[str, list[str]]:
    """root message-id -> the thread's PER-MESSAGE support texts (subject,
    sender, body, date of each message, one text per message). The NLI
    faithfulness scores each output sentence against each message and takes
    the max (entailment_rate_messages)."""
    from inboxpilot.mailparse import parse_mbox
    msgs = parse_mbox(mbox_path)
    by_root: dict[str, list] = {}
    for m in msgs:
        root = m.refs[0] if m.refs else m.message_id
        by_root.setdefault(root, []).append(m)
    support: dict[str, list[str]] = {}
    for root, thread in by_root.items():
        support[root] = [
            "\n".join(x for x in (m.subject or "", m.sender or "",
                                  m.body or "", m.date or "") if x)
            for m in thread
        ]
    return support


_SENT_RE = None


def _sentences(text: str) -> list[str]:
    global _SENT_RE
    if _SENT_RE is None:
        import re
        _SENT_RE = re.compile(r"[^.!?]+[.!?]?")
    out = [s.strip() for s in _SENT_RE.findall(text or "") if len(s.strip()) >= 10]
    return out or ([text.strip()] if (text or "").strip() else [])


def score_record_file(record_path: pathlib.Path, mbox_path: pathlib.Path,
                      judge: NliJudge | None = None) -> dict:
    """Score one bench record's recorded outputs (summaries or drafts) with the
    NLI judge and write the results into the record. Checkpointed per thread."""
    record_path = pathlib.Path(record_path)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    judge = judge or NliJudge()
    support = _thread_support_messages_by_root(mbox_path)
    role = record.get("role")
    if role not in ("summaries+actions", "drafts"):
        raise ValueError(f"nli_faithfulness: unsupported record role {role!r} "
                         f"(triage outputs are labels, not prose - no NLI applies)")
    role_key = "summary" if role == "summaries+actions" else "draft"
    text_of = ((lambda r: r["summary"]["summary"]) if role == "summaries+actions"
               else (lambda r: r["draft"]))
    staging = record_path.with_suffix(".nli.staging.json")
    per_thread: dict[str, dict] = {}
    if staging.is_file():
        prev = json.loads(staging.read_text(encoding="utf-8"))
        if prev.get("record") == record_path.name:
            per_thread = prev.get("per_thread") or {}
    rows = record.get("raw") or []
    for r in rows:
        root_id = r["root_id"]
        if root_id in per_thread:
            continue
        sents = _sentences(str(text_of(r) or ""))
        rate, entailed, total = judge.entailment_rate_messages(support.get(root_id) or [], sents)
        per_thread[root_id] = {"entailed": entailed, "total": total}
        if len(per_thread) % 25 == 0:
            staging.write_text(json.dumps(
                {"record": record_path.name, "per_thread": per_thread}), encoding="utf-8")
            print(f"[nli {record_path.name}] {len(per_thread)}/{len(rows)} threads scored",
                  flush=True)
    staging.unlink(missing_ok=True)
    entailed = sum(v["entailed"] for v in per_thread.values())
    total = sum(v["total"] for v in per_thread.values())
    nli = {
        role_key: {
            "faithfulness": round(entailed / total, 4) if total else 0.0,
            "entailed_sentences": entailed,
            "total_sentences": total,
        },
        "lexical_faithfulness_secondary": (
            record[role_key].get("faithfulness") if isinstance(record.get(role_key), dict) else None),
        "model": {"role": "nli_faithfulness", "repo": judge.entry["repo"],
                  "revision": judge.entry["revision"], "file": judge.entry["file"],
                  "sha256": judge.entry["sha256"]},
        "method": ("each output sentence is judged ENTAILED by the thread's support text "
                   "(bodies, subjects, senders, dates; tail-truncated to the 512-token "
                   "budget, quoted history preserved); entailed = the argmax label; "
                   "the score is the entailed-sentence fraction. The lexical overlap "
                   "metric stays recorded beside it as the reported secondary."),
        "per_thread": {k: v for k, v in sorted(per_thread.items())},
    }
    record["nli_faithfulness"] = nli
    record_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
    return record


def calibrate(judge: NliJudge | None = None) -> dict:
    """The seeded controls (tests/nli_calibration_controls.py): faithful
    paraphrases must be entailed at >= 0.9; planted unsupported facts must be
    rejected at >= 0.9. Returns the calibration receipt (pass rates + verdict)."""
    sys.path.insert(0, str(ROOT / "tests"))
    from nli_calibration_controls import CONTROLS
    judge = judge or NliJudge()
    faithful_hits = 0
    planted_hits = 0
    details_f: list[dict] = []
    details_p: list[dict] = []
    for premise, hypothesis, kind in CONTROLS:
        entailed, info = judge.entailed_batch(premise, [hypothesis])[0]
        row = {"entailed": entailed, "label": info["label"], "hypothesis": hypothesis}
        if kind == "faithful":
            faithful_hits += int(entailed)
            details_f.append(row)
        else:
            planted_hits += int(not entailed)
            details_p.append(row)
    n_f = sum(1 for _, _, k in CONTROLS if k == "faithful")
    n_p = len(CONTROLS) - n_f
    faithful_rate = faithful_hits / n_f
    planted_rate = planted_hits / n_p
    receipt = {
        "model": {"role": "nli_faithfulness", "repo": judge.entry["repo"],
                  "revision": judge.entry["revision"], "file": judge.entry["file"],
                  "sha256": judge.entry["sha256"]},
        "seeded_faithful_paraphrases": {"n": n_f, "entailed": faithful_hits,
                                        "rate": round(faithful_rate, 4),
                                        "bar": CALIBRATION_PASS_BAR},
        "seeded_planted_facts": {"n": n_p, "rejected": planted_hits,
                                  "rate": round(planted_rate, 4),
                                  "bar": CALIBRATION_PASS_BAR},
        "calibrated": faithful_rate >= CALIBRATION_PASS_BAR and planted_rate >= CALIBRATION_PASS_BAR,
    }
    return receipt


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--record", type=pathlib.Path, help="a bench record JSON to score")
    parser.add_argument("--mbox", type=pathlib.Path, help="the split's mbox (the premises)")
    parser.add_argument("--calibrate", action="store_true",
                        help="run the seeded calibration controls and exit")
    args = parser.parse_args(argv)
    if args.calibrate:
        receipt = calibrate()
        print(json.dumps(receipt, indent=2))
        return 0 if receipt["calibrated"] else 1
    if not args.record or not args.mbox:
        parser.error("--record and --mbox are required (or --calibrate)")
    record = score_record_file(args.record, args.mbox)
    nli = record["nli_faithfulness"]
    for role_key in ("summary", "draft"):
        if role_key in nli:
            print(f"nli_faithfulness[{record_path_role(record)}] {role_key}: "
                  f"{nli[role_key]}")
    return 0


def record_path_role(record: dict) -> str:
    return str(record.get("candidate", "?"))


if __name__ == "__main__":
    raise SystemExit(main())
