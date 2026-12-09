"""The I158 second-pass labels (the double-labelling sample, issue #158 fix 2).

30 threads (every 5th thread of the fair split by root message-id order — the
deterministic 20% sample), labelled a SECOND time COLD from
docs/eval/labelling_guide.md only: the thread list was shuffled (seed 158, the
order the dump script printed), the primary gold was not open, and these
labels were written down BEFORE any comparison. Both passes are by the building
agent (the guide's recorded limitation: test-retest reliability of one
labeller against the guide, not inter-rater reliability; no external AI
service and no candidate model involved).

Keyed by the dump's sample number (1-30); scripts/agreement_check.py resolves
the same seeded shuffle to root message-ids and computes Cohen's kappa (triage)
and the action span overlap (the machine never takes a hand-derived stat).
"""
from __future__ import annotations

# sample number -> {"bucket": ..., "actions": [{"kind", "task", "deadline"}]}
LABELS: dict[int, dict] = {
    1: {"bucket": "promotion", "actions": []},
    2: {"bucket": "waiting", "actions": []},
    3: {"bucket": "newsletter", "actions": []},
    4: {"bucket": "needs_reply", "actions": [
        {"kind": "reply", "task": "confirm the final piece count for the show",
         "deadline": "2026-11-30"},
    ]},
    5: {"bucket": "needs_reply", "actions": [
        {"kind": "reply", "task": "say whether the follow-up action ownership stays with Priya",
         "deadline": None},
    ]},
    6: {"bucket": "action", "actions": [
        {"kind": "task", "task": "sticker the samples to keep and send the list",
         "deadline": "2026-11-27"},
    ]},
    7: {"bucket": "action", "actions": [
        {"kind": "task", "task": "pick the handling tier for the transit contract",
         "deadline": "2026-12-04"},
    ]},
    8: {"bucket": "fyi", "actions": []},
    9: {"bucket": "promotion", "actions": []},
    10: {"bucket": "action", "actions": [
        {"kind": "task", "task": "send the updated tool inventory to the broker",
         "deadline": "2026-11-24"},
    ]},
    11: {"bucket": "action", "actions": [
        {"kind": "task", "task": "upload the layered project files to the archive drive",
         "deadline": "2026-12-05"},
    ]},
    12: {"bucket": "fyi", "actions": []},
    13: {"bucket": "fyi", "actions": []},
    14: {"bucket": "action", "actions": [
        {"kind": "task", "task": "sign the install brief and return it",
         "deadline": "2026-11-26"},
    ]},
    15: {"bucket": "action", "actions": [
        {"kind": "task", "task": "confirm the piece values in the insurance endorsement",
         "deadline": "2026-12-03"},
    ]},
    16: {"bucket": "waiting", "actions": []},
    17: {"bucket": "needs_reply", "actions": [
        {"kind": "reply", "task": "send the AV preferences for the guild evening talk",
         "deadline": "2026-12-14"},
    ]},
    18: {"bucket": "action", "actions": [
        {"kind": "task", "task": "review the cover proof and send the sign-off",
         "deadline": "2026-12-01"},
    ]},
    19: {"bucket": "waiting", "actions": []},
    20: {"bucket": "newsletter", "actions": []},
    21: {"bucket": "needs_reply", "actions": [
        {"kind": "reply", "task": "share the autumn teaser over-spend figure with Ines",
         "deadline": "2026-11-30"},
    ]},
    22: {"bucket": "waiting", "actions": []},
    23: {"bucket": "action", "actions": [
        {"kind": "task", "task": "photograph the two pieces and upload them with the title cards",
         "deadline": "2026-11-26"},
    ]},
    24: {"bucket": "newsletter", "actions": []},
    25: {"bucket": "fyi", "actions": []},
    26: {"bucket": "promotion", "actions": []},
    27: {"bucket": "promotion", "actions": []},
    28: {"bucket": "newsletter", "actions": []},
    29: {"bucket": "fyi", "actions": []},
    30: {"bucket": "needs_reply", "actions": [
        {"kind": "reply", "task": "choose between the two newsletter font pairings",
         "deadline": "2026-11-26"},
    ]},
}
