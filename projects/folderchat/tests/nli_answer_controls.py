"""The I161 NLI answer-metric judge's seeded calibration controls (issue #161 fix 2).

BEFORE the pinned NLI cross-encoder may score any bench record, it must pass
these controls (scripts/nli_answer_metric.py --calibrate, the bar 0.90 each
way) plus the REAL-DATA FLOOR (the extractive baseline's committed raw records
— see the script).

Each pair is exactly the shape the metric forms: PREMISE = one answer sentence
(the kind of sentence a correct constrained answer, or the extractive
baseline's key sentences, actually produces), HYPOTHESIS = one gold answer
fact (the fixture's real gold shapes — fragments like "$500 per trip",
whole-sentence golds, and the ", and "-joined multihop conjunctions split
into their facts).

* FAITHFUL controls: meaning-preserving paraphrases and reorderings of the
  fixture world's true facts. A judge that calls these unentailed is the
  word-overlap disease again and is NOT fit for use.
* PLANTED controls: plausible but UNSUPPORTED claims about the same world —
  wrong numbers, wrong owners, half the conjunction, irrelevant-but-true
  sentences. A judge that entails these cannot catch hallucination and is
  NOT fit for use.

Every premise is hand-written in the Meridian Freight fixture world
(scripts/gen_fixtures.py FACTS); no model generated any of these pairs.
Kind is "faithful" or "planted".
"""
from __future__ import annotations

CONTROLS: list[tuple[str, str, str]] = [
    # ---- faithful paraphrases (must be ENTAILED >= 0.90) ----
    ("The travel reimbursement limit is $500 per trip.", "$500 per trip", "faithful"),
    ("Employees are reimbursed for travel expenses up to $500 for each trip.",
     "$500 per trip", "faithful"),
    ("Reimbursement for travel expenses is capped at $500 per trip.",
     "$500 per trip", "faithful"),  # the real key-sentence shape (the floor's distribution)
    ("The standard domestic per diem is $65 per day.", "$65 per day", "faithful"),
    ("Workers travelling domestically receive a daily allowance of 65 dollars.",
     "$65 per day", "faithful"),
    ("Tier 2 cities (Chicago, Austin, Denver) have a per diem of $65 per day.",
     "$65 per day", "faithful"),  # the real per-diem table sentence vs its gold
    ("All flights must be booked in economy class.", "economy class", "faithful"),
    ("Flight reimbursement covers only the economy cabin.", "economy class", "faithful"),
    ("Rental cars are reimbursed only for the compact category.",
     "the compact category", "faithful"),
    ("The company will only pay for compact-category rental cars.",
     "the compact category", "faithful"),
    ("No, flights must be booked in economy class.",
     "No, flights must be booked in economy class.", "faithful"),
    ("The Head of Engineering is Ravi Patel, and the scanner rollout is scheduled for March 2027.",
     "The Head of Engineering is Ravi Patel and the scanner rollout is scheduled for March 2027.",
     "faithful"),  # a reordered multihop gold (both facts, one sentence)
    ("Ravi Patel is the Head of Engineering.", "The Head of Engineering is Ravi Patel",
     "faithful"),  # the fact split out of the conjunction
    ("The Corvex CX-400 scanner rollout is scheduled for March 2027.",
     "the scanner rollout is scheduled for March 2027", "faithful"),
    ("Passwords must be rotated every 90 days.",
     "Passwords must be rotated every 90 days", "faithful"),
    ("Security incidents must be reported to the security hotline within 24 hours.",
     "security incidents must be reported within 24 hours", "faithful"),
    ("Unused PTO can be carried over to the next year up to a maximum of 5 days.",
     "up to 5 days", "faithful"),
    ("Travel bookings require approval from the employee's direct manager.",
     "the employee's direct manager", "faithful"),
    ("Full-time employees receive 22 days of paid time off per year.",
     "22 days", "faithful"),
    ("The company 401k match is 4 percent of salary.",
     "The 401k match is 4 percent of salary", "faithful"),
    # ---- planted wrong facts (must be REJECTED >= 0.90) ----
    ("The travel reimbursement limit is $750 per trip.", "$500 per trip", "planted"),
    ("The standard domestic per diem is $95 per day.", "$65 per day", "planted"),
    ("All flights must be booked in business class.", "economy class", "planted"),
    ("Rental cars are reimbursed only for the luxury category.",
     "the compact category", "planted"),
    ("The Head of Engineering is Marta Kovacs.",
     "The Head of Engineering is Ravi Patel", "planted"),
    ("The scanner rollout is scheduled for March 2027.",
     "The Head of Engineering is Ravi Patel and the scanner rollout is scheduled for March 2027.",
     "planted"),  # HALF the conjunction: a partial answer must not count as the gold
    ("Full-time employees receive 15 days of paid time off per year.",
     "22 days", "planted"),
    ("Passwords must be rotated every 30 days.",
     "Passwords must be rotated every 90 days", "planted"),
    ("Travel expense claims must be submitted within 60 days of returning.",
     "within 30 days", "planted"),
    ("In 2024 the reimbursement cap was $500 per trip.", "$400 per trip", "planted"),
    ("The company 401k match is 10 percent of salary.",
     "The 401k match is 4 percent of salary", "planted"),
    ("The standard workweek is 40 hours, Monday to Friday.",
     "$500 per trip", "planted"),  # true but irrelevant: neutral, not entailment
]
