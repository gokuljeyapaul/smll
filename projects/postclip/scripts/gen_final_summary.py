#!/usr/bin/env python3
"""Generate the final accounting summary (docs/evidence/D1/summary.json).

Phase COMPLETE requires the newest summary to account for EVERY acceptance
ID at once. D1 is the Stage-D final-delivery accounting this repo's
verify_evidence.py ranks above every Stage-L slice (slice_num: D* > S*).

Honesty rules honored here:
  - every entry is copied VERBATIM from the committed summaries that earned
    it (S6 for A01-A31, DV3's restated A24 - the current demo record, after
    the owner's 2026-12-14 re-record retired the DV2-era record per the
    keep-the-latest rule - and R2-4 for A32-A46, the full-suite re-affirmation
    on the cleaned final tree); nothing is re-stated by hand and no test is
    re-run here;
  - verify_evidence.py independently re-validates every PASS against the
    committed JUnit receipts;
  - the source_digest is computed fresh from the working tree, so the
    final accounting is digest-matched to the tree it ships on.
"""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence"


def load(name: str) -> dict:
    return json.loads((EV / name / "summary.json").read_text())


def main() -> int:
    s6 = load("S6")
    dv3 = load("DV3")
    r24 = load("R2-4")

    acceptance = {}
    # A01-A31 as earned by the S6 conformance run, EXCEPT A24, which is
    # restated onto the CURRENT full demo record (DV3 after the owner's
    # 2026-12-14 re-record; the DV2-era record was retired per the
    # keep-the-latest rule — supersedes record in video_manifest.json).
    for aid, entry in s6["acceptance"].items():
        if aid == "A24":
            continue
        acceptance[aid] = entry
    if "A24" not in dv3["acceptance"]:
        print("gen_final_summary: DV3 summary has no A24 (the current record)", file=sys.stderr)
        return 1
    acceptance["A24"] = dv3["acceptance"]["A24"]
    # A32-A46 as re-affirmed on the cleaned final tree by R2-4's full-suite run.
    for aid, entry in r24["acceptance"].items():
        acceptance[aid] = entry

    digest = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "verify_evidence.py"), "--print-digest"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()

    summary = {
        "slice": "D1",
        "source_digest": digest,
        "tested_on": s6.get("tested_on"),
        "acceptance": acceptance,
        "commands": [
            "Final accounting aggregation (no test re-run; the receipts are committed):",
            "  A01-A31 (minus A24): verbatim from docs/evidence/S6/summary.json (the S6 conformance run)",
            "  A24: verbatim from docs/evidence/DV3/summary.json (the current full demo record - the owner's 2026-12-14 re-record on the current app; the DV2-era record was retired per the keep-the-latest rule)",
            "  A32-A46: verbatim from docs/evidence/R2-4/summary.json (the full-suite re-affirmation on the cleaned final tree)",
            "  statuses independently re-validated against the committed JUnit by scripts/verify_evidence.py (COMPLETE-phase rule: every ID accounted for in the newest summary)",
        ],
        "owner_visual": s6.get("owner_visual"),
        "videos_manifest": "../../video_manifest.json",
        "limitations": (
            "The project's standing honest boundaries live in docs/KNOWN_LIMITS.md. "
            "A27/A30 remain NOT_RUN (the plan's optional real-device pass, owner-gated). "
            "The phase went COMPLETE on the owner's 2026-12-05 completion decision "
            "(O03-O05/O07-O09 closed by it; O06 by the 2026-11-26 removal decision; "
            "O01/O02 confirmed earlier)."
        ),
    }

    out = EV / "D1" / "summary.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2, sort_keys=False) + "\n")
    print(f"gen_final_summary: wrote {out.relative_to(ROOT)} "
          f"({len(acceptance)} acceptance IDs, digest {digest[:12]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
