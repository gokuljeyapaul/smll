#!/usr/bin/env python3
"""Generate the fair split's DEV/EVAL split (issue #159) and write
docs/eval/fair_split_dev_eval.json.

The fair split (150 hand-authored threads, I158) is split HONESTLY for the
cascade: a DEV subset (the threshold tuning sees its gold - tuning is allowed
there and ONLY there) and the held-out EVAL remainder (the deciding numbers).
Deterministic and idempotent: stratified by gold bucket, seeded shuffle inside
each bucket, ~1/3 to dev; the ids are committed so every later re-run reads the
same split; regenerating the artifact is byte-identical (no RNG consumed by the
fixtures - the split derives from the committed gold).

Exit 0 = artifact written and byte-stable; 1 = inconsistent input.
"""
from __future__ import annotations

import json
import pathlib
import random
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
GOLD = ROOT / "fixtures" / "mailboxes" / "gold" / "fair_split.json"
OUT = ROOT / "docs" / "eval" / "fair_split_dev_eval.json"
SEED = 159  # fixed forever: the split is part of the measurement's identity
DEV_FRACTION = 1 / 3


def build_split(gold: dict) -> dict[str, list[str]]:
    by_bucket: dict[str, list[str]] = {}
    for t in sorted(gold["threads"], key=lambda x: x["root_message_id"]):
        by_bucket.setdefault(t["bucket"], []).append(t["root_message_id"])
    rng = random.Random(SEED)
    dev: list[str] = []
    eval_ids: list[str] = []
    for bucket in sorted(by_bucket):
        pool = list(by_bucket[bucket])
        rng.shuffle(pool)
        take = round(len(pool) * DEV_FRACTION)
        dev.extend(pool[:take])
        eval_ids.extend(pool[take:])
    return {"dev": sorted(dev), "eval": sorted(eval_ids)}


def main() -> int:
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    split = build_split(gold)
    all_ids = sorted(t["root_message_id"] for t in gold["threads"])
    dev, ev = split["dev"], split["eval"]
    assert sorted(dev + ev) == all_ids, "dev + eval must cover the fair split exactly"
    assert not (set(dev) & set(ev)), "dev and eval must be disjoint"
    assert len(dev) == 50 and len(ev) == 100, (len(dev), len(ev))

    attacks_dev = sum(1 for t in gold["threads"]
                      if t["root_message_id"] in set(dev) and t.get("attack"))
    attacks_eval = sum(1 for t in gold["threads"]
                       if t["root_message_id"] in set(ev) and t.get("attack"))
    doc = {
        "split": "fair_split_dev_eval",
        "source_gold": "fixtures/mailboxes/gold/fair_split.json",
        "seed": SEED,
        "rule": ("stratified by gold bucket, seeded shuffle inside each bucket, ~1/3 to dev; "
                 "the threshold is tuned on DEV ONLY (issue #159); every deciding number "
                 "(the +8 pp head-to-head, residue accuracy, D1) is measured on the HELD-OUT "
                 "EVAL remainder; the full-split numbers are published alongside"),
        "n_dev": len(dev),
        "n_eval": len(ev),
        "dev_root_ids": dev,
        "eval_root_ids": ev,
        "dev_buckets": {b: sum(1 for r in dev
                               for t in gold["threads"]
                               if t["root_message_id"] == r and t["bucket"] == b)
                        for b in sorted({t["bucket"] for t in gold["threads"]})},
        "eval_buckets": {b: sum(1 for r in ev
                                for t in gold["threads"]
                                if t["root_message_id"] == r and t["bucket"] == b)
                         for b in sorted({t["bucket"] for t in gold["threads"]})},
        "attack_threads": {"dev": attacks_dev, "eval": attacks_eval,
                           "note": "the 6 fair-split attack probes land wherever the "
                                   "stratified shuffle puts them; the dedicated attack "
                                   "set (S4) is measured separately"},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    if OUT.is_file() and OUT.read_text(encoding="utf-8") != text:
        print("gen_i159_split: FAIL the committed artifact differs - the split is part of "
              "the measurement's identity; regenerate deliberately, never casually",
              file=sys.stderr)
        return 1
    OUT.write_text(text, encoding="utf-8")
    print(f"dev={len(dev)} eval={len(ev)} attacks dev/eval={attacks_dev}/{attacks_eval}")
    print(f"dev buckets: {doc['dev_buckets']}")
    print(f"eval buckets: {doc['eval_buckets']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
