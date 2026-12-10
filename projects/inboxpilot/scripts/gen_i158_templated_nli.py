#!/usr/bin/env python3
"""Rescore the TEMPLATED split's committed records with the NLI judge (I158).

The historical S0/S1/S2 records (docs/evidence/S{0,1,2}/eval/) are the published
numbers of their slices - this script NEVER modifies them. It reads their raw
rows (the outputs the engines recorded at measurement time; the engines are
never re-asked - the skill rule), scores every recorded summary/draft sentence
against its thread's support text with the pinned NLI cross-encoder (the
meaning-based faithfulness, issue #158 fix 4), and writes the per-engine
per-role numbers to docs/evidence/I158/eval/templated_nli.json. Checkpointed:
per-thread counts stage beside the output and a re-run resumes.

Usage: python3 scripts/gen_i158_templated_nli.py   (exit 0 = written)
"""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src"))

from nli_faithfulness import NliJudge, _sentences, _thread_support_messages_by_root  # noqa: E402

EVAL_MBOX = ROOT / "fixtures" / "mailboxes" / "eval600.mbox"
OUT = ROOT / "docs" / "evidence" / "I158" / "eval" / "templated_nli.json"
SOURCES = [
    ("summary", "baseline", ROOT / "docs/evidence/S1/eval/s1_baseline.json"),
    ("summary", "slm", ROOT / "docs/evidence/S1/eval/s1_qwen3-4b-instruct.json"),
    ("draft", "baseline", ROOT / "docs/evidence/S2/eval/s2_baseline.json"),
    ("draft", "slm", ROOT / "docs/evidence/S2/eval/s2_qwen3-4b-instruct.json"),
]
LEXICAL_KEY = {"summary": ("summary", "faithfulness"),
               "draft": ("draft", "faithfulness")}


def main() -> int:
    judge = NliJudge()
    support = _thread_support_messages_by_root(EVAL_MBOX)
    staging = OUT.with_suffix(".staging.json")
    state: dict = {}
    if staging.is_file():
        prev = json.loads(staging.read_text(encoding="utf-8"))
        if prev.get("mbox") == EVAL_MBOX.name:
            state = prev.get("roles") or {}
    out_roles: dict = {}
    for role_key, engine, path in SOURCES:
        record = json.loads(path.read_text(encoding="utf-8"))
        tag = f"{role_key}:{engine}"
        per_thread = dict(state.get(tag) or {})
        rows = record.get("raw") or []
        text_of = ((lambda r: r["summary"]["summary"]) if role_key == "summary"
                   else (lambda r: r["draft"]))
        for r in rows:
            root_id = r["root_id"]
            if root_id in per_thread:
                continue
            sents = _sentences(str(text_of(r) or ""))
            _, entailed, total = judge.entailment_rate_messages(support.get(root_id) or [], sents)
            per_thread[root_id] = {"entailed": entailed, "total": total}
            if len(per_thread) % 50 == 0:
                print(f"[templated-nli {tag}] {len(per_thread)}/{len(rows)} threads", flush=True)
        state[tag] = per_thread
        staging.write_text(json.dumps({"mbox": EVAL_MBOX.name, "roles": state}), encoding="utf-8")
        entailed = sum(v["entailed"] for v in per_thread.values())
        total = sum(v["total"] for v in per_thread.values())
        lex_path, lex_key = LEXICAL_KEY[role_key]
        out_roles[tag] = {
            "nli_faithfulness": round(entailed / total, 4) if total else 0.0,
            "entailed_sentences": entailed,
            "total_sentences": total,
            "lexical_faithfulness_secondary": record[lex_path][lex_key],
            "source_record": str(path.relative_to(ROOT)),
            "n_threads": len(rows),
        }
        print(f"templated-nli {tag}: nli={out_roles[tag]['nli_faithfulness']} "
              f"(lexical secondary {out_roles[tag]['lexical_faithfulness_secondary']})")
    staging.unlink(missing_ok=True)
    doc = {
        "split": "templated",
        "note": "the meaning-based (NLI) faithfulness of the TEMPLATED split's "
                "historical records - scored from their recorded raw rows "
                "(measurement-time outputs, engines never re-asked; the S1/S2 "
                "records themselves are untouched). The templated split is the "
                "regression anchor; it is flagged SATURATED on its deciding "
                "metrics (tests/fair_gates.py) and does not decide defaults.",
        "model": {"role": "nli_faithfulness", "repo": judge.entry["repo"],
                  "revision": judge.entry["revision"], "file": judge.entry["file"],
                  "sha256": judge.entry["sha256"]},
        "roles": out_roles,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"gen_i158_templated_nli: wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
