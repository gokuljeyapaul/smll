#!/usr/bin/env python3
"""The I158 double-labelling agreement check (issue #158 fix 2).

Computes, BY MACHINE, the agreement between the primary gold
(fixtures/mailboxes/gold/fair_split.json) and the second-pass labels
(tests/fair_split_second_pass.py - the cold re-labelling of the 20% sample
per docs/eval/labelling_guide.md):

* Cohen's kappa over the triage buckets of the 30 sampled threads;
* the action span overlap: for every sampled thread where both passes carry an
  action, the Jaccard overlap of the two task texts' content tokens, plus exact
  kind and deadline agreement;
* every disagreement, with the recorded resolution (the primary gold stands as
  committed unless the guide says otherwise; the second pass is the reliability
  probe, and the found disagreements are the honest record of where the guide
  admits two readings).

Writes fixtures/fair_split/labelling/agreement.json. Exit 0 = stats written.
"""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tests"))

from fair_split_second_pass import LABELS  # noqa: E402

GOLD = ROOT / "fixtures" / "mailboxes" / "gold" / "fair_split.json"
OUT = ROOT / "fixtures" / "fair_split" / "labelling" / "agreement.json"
SAMPLE_MAP = ROOT / "fixtures" / "fair_split" / "labelling" / "second_pass_map.json"
SAMPLE_STRIDE = 5  # every 5th thread by root-id order = the deterministic 20% sample

STOP = frozenset("a an the and or of to for by with from in on at is are was were be been "
                "this that these those it its his her their our your my me you i".split())


def content_tokens(text: str) -> set[str]:
    words = [w.strip(".,:;!?()'\"").lower() for w in (text or "").split()]
    return {w for w in words if len(w) >= 3 and w not in STOP and not w.isdigit()}


def cohen_kappa(a: list[str], b: list[str]) -> float:
    assert len(a) == len(b)
    labels = sorted(set(a) | set(b))
    n = len(a)
    po = sum(1 for x, y in zip(a, b, strict=True) if x == y) / n
    pe = sum((a.count(lb) / n) * (b.count(lb) / n) for lb in labels)
    return (po - pe) / (1 - pe) if pe < 1.0 else 1.0


def main() -> int:
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    threads = sorted(gold["threads"], key=lambda t: t["root_message_id"])
    sample = threads[::SAMPLE_STRIDE]
    assert len(sample) == 30, len(sample)
    # the dump order the second pass was written against, recovered from the dump
    # itself and committed (set-iteration order is not a stable shuffle)
    sample_map = json.loads(SAMPLE_MAP.read_text(encoding="utf-8"))
    root_by_sample_no = {int(no): root for no, root in sample_map.items()}
    assert sorted(root_by_sample_no.values()) == sorted(t["root_message_id"] for t in sample), (
        "the committed second-pass map must cover exactly the 20% sample")
    by_root = {t["root_message_id"]: t for t in sample}

    primary_buckets: list[str] = []
    second_buckets: list[str] = []
    bucket_disagreements: list[dict] = []
    action_rows: list[dict] = []
    for no in sorted(root_by_sample_no):
        root = root_by_sample_no[no]
        primary = by_root[root]
        second = LABELS[no]
        primary_buckets.append(primary["bucket"])
        second_buckets.append(second["bucket"])
        if primary["bucket"] != second["bucket"]:
            bucket_disagreements.append({
                "sample": no, "root_message_id": root,
                "primary": primary["bucket"], "second_pass": second["bucket"],
                "resolution": "the primary stands (committed gold); the second-pass "
                              "reading is recorded here",
            })
        pa = primary["actions"]
        sa = second["actions"]
        if pa and sa:
            overlap = (len(content_tokens(pa[0]["task"]) & content_tokens(sa[0]["task"]))
                       / len(content_tokens(pa[0]["task"]) | content_tokens(sa[0]["task"]))
                       if content_tokens(pa[0]["task"]) | content_tokens(sa[0]["task"]) else 0.0)
            action_rows.append({
                "sample": no, "root_message_id": root,
                "task_token_overlap": round(overlap, 4),
                "kind_agree": pa[0]["kind"] == sa[0]["kind"],
                "deadline_primary": pa[0]["deadline"], "deadline_second": sa[0]["deadline"],
                "deadline_agree": pa[0]["deadline"] == sa[0]["deadline"],
            })

    kappa = cohen_kappa(primary_buckets, second_buckets)
    bucket_agree = sum(1 for x, y in zip(primary_buckets, second_buckets, strict=True) if x == y)
    overlaps = [r["task_token_overlap"] for r in action_rows]
    mean_overlap = sum(overlaps) / len(overlaps) if overlaps else 0.0
    kind_agree = sum(1 for r in action_rows if r["kind_agree"])
    deadline_agree = sum(1 for r in action_rows if r["deadline_agree"])
    deadline_disagreements = [r for r in action_rows if not r["deadline_agree"]]

    out = {
        "sample": {"n": len(sample), "stride": SAMPLE_STRIDE,
                   "second_pass_map": "fixtures/fair_split/labelling/second_pass_map.json",
                   "note": "every 5th thread by root-id order, shuffled for the cold "
                           "second pass; both passes by the building agent per the "
                           "guide's recorded limitation (test-retest reliability, not "
                           "inter-rater reliability)"},
        "triage": {
            "cohens_kappa": round(kappa, 4),
            "raw_agreement": round(bucket_agree / len(sample), 4),
            "n": len(sample),
            "primary_counts": {b: primary_buckets.count(b) for b in sorted(set(primary_buckets))},
            "second_pass_counts": {b: second_buckets.count(b) for b in sorted(set(second_buckets))},
            "disagreements": bucket_disagreements,
        },
        "actions": {
            "threads_with_both_passes": len(action_rows),
            "mean_task_token_overlap": round(mean_overlap, 4),
            "overlap_at_least_half": round(
                sum(1 for o in overlaps if o >= 0.5) / len(overlaps), 4) if overlaps else 0.0,
            "kind_agreement": round(kind_agree / len(action_rows), 4) if action_rows else 0.0,
            "deadline_exact_agreement": round(deadline_agree / len(action_rows), 4) if action_rows else 0.0,
            "deadline_disagreements": deadline_disagreements,
            "note": "span overlap = Jaccard of the two passes' action task texts' "
                    "content tokens; the deadline disagreement rows record the "
                    "second pass's reading (the primary stands as committed gold)",
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"agreement_check: triage kappa={out['triage']['cohens_kappa']} "
          f"(raw {out['triage']['raw_agreement']}), "
          f"actions mean overlap={out['actions']['mean_task_token_overlap']}, "
          f"kind agreement={out['actions']['kind_agreement']}, "
          f"deadline exact agreement={out['actions']['deadline_exact_agreement']}")
    print(f"agreement_check: wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
