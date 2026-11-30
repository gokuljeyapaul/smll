#!/usr/bin/env python3
"""Run the S4 per-language eval (A17) for every configured language and write
each language's evidence JSON (docs/evidence/S4/eval/<code>.json).

The per-language eval measures, with the real pinned components on the
language's own synthetic fixtures (scripts/gen_s4_language_fixtures.py):
  retrieval  recall@8 per mode (bar: hybrid >= 0.90, the A03 bar),
  answer     the shipped passages path (bar: gold-span surfacing >= 0.80),
  slm        the pinned model's own capability in the language on a fixed
             subset (the plan's ship-rule bars; raw per-question captures).

The language's verdict (retrieval AND answer) is DATA: config/languages.yaml's
eval.verdict must equal it (validated at startup; an enabled language must have
verdict pass). This script never edits the config — the operator (the delivery
slice) records what was measured.

Usage (from the project root):
  .venv/bin/python scripts/run_s4_language_eval.py                     # all languages, with SLM
  .venv/bin/python scripts/run_s4_language_eval.py --langs es --no-slm # one language, retrieval+answer only
  .venv/bin/python scripts/run_s4_language_eval.py --verify           # recompute R+A on the final tree
                                                       and assert the committed verdicts reproduce
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

OUT_DEFAULT = ROOT / "docs" / "evidence" / "S4" / "eval"
SCRATCH = ROOT / ".cache" / "s4-eval"


def _languages_raw() -> dict:
    doc = yaml.safe_load((ROOT / "config" / "languages.yaml").read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or not isinstance(doc.get("languages"), dict):
        raise SystemExit("config/languages.yaml: expected 'default' + 'languages'")
    return doc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--langs", default="", help="comma-separated language codes (default: all configured)")
    ap.add_argument("--no-slm", action="store_true", help="skip the SLM subset (retrieval + answer only)")
    ap.add_argument("--slm-answerable", type=int, default=3)
    ap.add_argument("--slm-unanswerable", type=int, default=1)
    ap.add_argument("--verify", action="store_true",
                    help="recompute retrieval+answer on this tree and assert the committed "
                         "verdicts reproduce (no SLM, no writes)")
    args = ap.parse_args()

    config = _languages_raw()
    codes = [c.strip() for c in args.langs.split(",") if c.strip()] or sorted(config["languages"])
    problems: list[str] = []
    for code in codes:
        entry = config["languages"].get(code)
        if entry is None:
            raise SystemExit(f"language {code!r} is not configured in config/languages.yaml")
        out_path = ROOT / entry["eval"]["evidence"]
        from folderchat.language_eval import evaluate_language

        SCRATCH.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH, prefix=f"{code}-") as td:
            doc = evaluate_language(
                code, entry, data_dir=pathlib.Path(td), run_slm=not (args.no_slm or args.verify),
                slm_answerable=args.slm_answerable, slm_unanswerable=args.slm_unanswerable,
                corpus_root=ROOT)
        if args.verify:
            committed = json.loads(out_path.read_text(encoding="utf-8"))
            for key in ("retrieval", "answer"):
                got, want = doc[key]["pass"], committed[key]["pass"]
                if got != want:
                    problems.append(f"{code}: {key} pass={got} but the committed evidence says {want}")
            verdict = "pass" if doc["retrieval"]["pass"] and doc["answer"]["pass"] else "fail"
            if verdict != committed["verdict"]:
                problems.append(f"{code}: fresh verdict {verdict!r} != committed {committed['verdict']!r}")
            if verdict != entry["eval"]["verdict"]:
                problems.append(f"{code}: fresh verdict {verdict!r} != config verdict "
                                f"{entry['eval']['verdict']!r}")
            print(f"[verify] {code}: retrieval={doc['retrieval']['pass']} "
                  f"(recall@8={doc['retrieval']['recall_at_k']:.3f}) "
                  f"answer={doc['answer']['pass']} (surfacing={doc['answer']['surfacing_rate']:.3f}) "
                  f"-> verdict {verdict!r} (committed {committed['verdict']!r})")
            continue
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        slm_note = ""
        if "slm" in doc:
            s = doc["slm"]
            slm_note = (f"; slm subset {len(s['subset_ids'])} asks: answer_f1={s['answer_f1']} "
                        f"baseline_f1={s['baseline_answer_f1']} cite={s['citation_precision']} "
                        f"abstain_f1={s['abstention_f1']} ship_rule_pass={s['ship_rule_pass']}")
        print(f"[eval] {code} ({entry.get('name', code)}): retrieval pass={doc['retrieval']['pass']} "
              f"(recall@8={doc['retrieval']['recall_at_k']:.3f}), "
              f"answer pass={doc['answer']['pass']} (surfacing={doc['answer']['surfacing_rate']:.3f})"
              f"{slm_note} -> verdict {doc['verdict']!r} -> {out_path}")
    if problems:
        print("VERIFY FAILED:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    if args.verify:
        print("verify: every committed per-language verdict reproduces on this tree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
