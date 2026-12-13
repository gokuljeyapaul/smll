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

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))

from inboxpilot.entailment import NliJudge as _ProductJudge  # noqa: E402 - after the src path insert

MODELS_DIR = ROOT / ".cache" / "models"
MANIFEST_PATH = HERE / "model_manifest.json"
CALIBRATION_PASS_BAR = 0.9


class NliJudge(_ProductJudge):
    """The measurement entry point: the product's judge (inboxpilot.entailment,
    moved there for #160 - one implementation) with this script's default
    paths."""

    def __init__(self, models_dir: pathlib.Path | None = None,
                 manifest_path: pathlib.Path | None = None) -> None:
        super().__init__(models_dir or MODELS_DIR, manifest_path or MANIFEST_PATH)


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
