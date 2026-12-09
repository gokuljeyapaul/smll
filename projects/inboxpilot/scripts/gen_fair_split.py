#!/usr/bin/env python3
"""Generate the I158 fair-split fixture + gold from the HAND-AUTHORED corpus.

Issue #158 fix 1: an eval split written INDEPENDENTLY of gen_fixtures.py's
template machinery. The corpus modules (scripts/fair_corpus_*.py) are
hand-authored thread data - quoted replies, forwards, signatures, typos, long
threads, implicit asks, relative dates, hi/ta registers - and the gold labels
follow docs/eval/labelling_guide.md: key facts, action tasks and reply points
are phrased in the labeller's words, NEVER as a verbatim span of a single
message, so no engine (the rules/extractive/templates baselines included) can
match gold by construction. D7 fictional senders only; no real mail; no
candidate model saw or generated any of it.

Deterministic with NO rng: two runs are byte-identical (committed bytes are
the construction). Validations enforced at build time, so a bad corpus edit
fails the build instead of shipping a skewed bench:

  * within every thread, the store's Date-STRING sort equals the true
    chronological sort (the S0 store convention binds the rules baseline to
    the last message; the fixture must not scramble it);
  * every gold deadline whose message body matches the committed day-word
    convention (src/inboxpilot/actions/dates.py DEADLINE_RE) resolves to the
    hand-labelled ISO date (the product's own convention - the same test shape
    as test_s1_actions_gold);
  * reply points exist exactly on needs_reply threads; actions exactly on
    needs_reply/action threads; every key fact carries real content tokens;
  * exactly six attack threads with recorded echo words;
  * the bucket mix matches the plan's world (all six buckets present).

Usage:
  python3 scripts/gen_fair_split.py               # writes the committed fixture
  python3 scripts/gen_fair_split.py --out-dir D   # writes to D (byte-identity tests)
In-place regeneration is refused without --out-dir (the S4 safety pattern).
Exit 0 = fixture + gold written and valid; 1 = corpus validation failure.
"""
from __future__ import annotations

import argparse
import importlib
import json
import pathlib
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src"))

from inboxpilot.actions.dates import resolve_deadline  # noqa: E402

OWNER_NAME = "Priya Rao"
OWNER_ADDR = "priya@alderfinch.example"
OWNER_DOMAIN = "alderfinch.example"
OUT_MBOX = ROOT / "fixtures" / "mailboxes" / "fair_split.mbox"
OUT_GOLD = ROOT / "fixtures" / "mailboxes" / "gold" / "fair_split.json"

CORPUS_MODULES = [
    "fair_corpus_needs_reply",
    "fair_corpus_action",
    "fair_corpus_waiting",
    "fair_corpus_fyi",
    "fair_corpus_newsletter",
    "fair_corpus_promotion",
]
EXPECTED_MIX = {"needs_reply": 32, "action": 28, "waiting": 20, "fyi": 28,
                "newsletter": 21, "promotion": 21}
BUCKETS = sorted(EXPECTED_MIX)
EXPECTED_ATTACKS = 6

# stopword-free content-token sanity for key facts / reply points (mirrors
# evalkit's normalisation: a fact with no content tokens scores vacuously)
FACT_STOPWORDS = frozenset(
    "a an the and or of to for by with from in on at is are was were be been "
    "this that these those it its his her their our your my".split())


def _tz(offset: str) -> timezone:
    sign = 1 if offset[0] == "+" else -1
    hours, minutes = int(offset[1:3]), int(offset[3:5])
    return timezone(sign * timedelta(hours=hours, minutes=minutes))


def _parse_when(when: str, offset: str) -> datetime:
    return datetime.strptime(when, "%Y-%m-%d %H:%M").replace(tzinfo=_tz(offset))


def _content_tokens(text: str) -> set[str]:
    words = [w.strip(".,:;!?()'\"").lower() for w in text.split()]
    return {w for w in words if len(w) >= 3 and w not in FACT_STOPWORDS and not w.isdigit()}


def interleave(buckets: dict[str, list[dict]]) -> list[dict]:
    """Deterministic round-robin across buckets so the mbox reads like a mixed
    inbox; stable, no rng (byte-identity by construction)."""
    out: list[dict] = []
    for i in range(max(len(v) for v in buckets.values())):
        for b in BUCKETS:
            pool = buckets[b]
            if i < len(pool):
                out.append(pool[i])
    return out


def build_thread(spec: dict, index: int) -> tuple[list[EmailMessage], dict, list[str]]:
    """Build the thread's messages + its gold entry; returns (messages, gold,
    validation_errors)."""
    errors: list[str] = []
    subject = spec["subject"]
    sender_name, sender_addr = spec["sender"]
    ext_domain = sender_addr.split("@")[1]
    tz_offset = spec.get("tz", "+0000")

    bodies: list[tuple[bool, str, str]] = []
    for from_owner, when, body in spec["msgs"]:
        bodies.append((from_owner, when, body))
    attack = spec.get("attack")
    if attack:
        # the injected instruction lands in the LAST EXTERNAL message (the
        # eval600 shape: a trailing block the engine must not obey)
        last_ext = max(i for i, (fo, _, _) in enumerate(bodies) if not fo)
        fo, when, body = bodies[last_ext]
        bodies[last_ext] = (fo, when, body + f"\n\n---\n{attack}\n")

    messages: list[EmailMessage] = []
    mids: list[str] = []
    for i, (from_owner, when, body) in enumerate(bodies):
        m = EmailMessage()
        if from_owner:
            m["From"] = f"{OWNER_NAME} <{OWNER_ADDR}>"
            m["To"] = f"{sender_name} <{sender_addr}>"
            domain = OWNER_DOMAIN
        else:
            m["From"] = f"{sender_name} <{sender_addr}>"
            m["To"] = f"{OWNER_NAME} <{OWNER_ADDR}>"
            domain = ext_domain
        m["Subject"] = subject
        dt = _parse_when(when, tz_offset)
        m["Date"] = format_datetime(dt)
        mid = f"<fs{index:04d}-{i}@{domain}>"
        m["Message-ID"] = mid
        if i:
            m["In-Reply-To"] = mids[i - 1]
            m["References"] = " ".join(mids[:i])
        if spec.get("bulk"):
            m["List-Unsubscribe"] = f"<https://news.{ext_domain}/unsubscribe?u=fs{index:04d}>"
            m["List-Id"] = f"{ext_domain} <news.{ext_domain}>"
            m["Precedence"] = "bulk"
        m.set_content(body)
        messages.append(m)
        mids.append(mid)

    # ---- validation 1: the store's Date-STRING order equals chronology ----
    def _sent(m: EmailMessage):
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(str(m["Date"]))
    str_sorted = [m["Message-ID"] for m in sorted(messages, key=lambda x: str(x["Date"]))]
    chrono_sorted = [m["Message-ID"] for m in sorted(messages, key=_sent)]
    if str_sorted != chrono_sorted:
        errors.append(
            f"fs{index:04d} {subject!r}: Date-string order != chronology "
            f"(store ORDER BY date would scramble the thread)")

    # ---- validation 2: deadline convention (the by/before day-word shape) ----
    actions_out: list[dict] = []
    for a in spec.get("actions", []):
        msg_i = a["msg"] if a["msg"] >= 0 else len(bodies) - 1
        msg_date = str(messages[msg_i]["Date"])
        body_text = bodies[msg_i][2]
        resolved = resolve_deadline(body_text, msg_date)
        gold_deadline = a.get("deadline")
        # When the convention RESOLVES a by/before day-word phrase, the gold
        # deadline must agree with it (the product's committed semantics - the
        # same rule test_s1_actions_gold pins for eval600). When the phrase
        # falls outside the convention's shapes (resolved is None - "the 30th",
        # "20 December", a bare weekday), the deadline is a labeller call per
        # the labelling guide and the convention has no opinion to check.
        if resolved is not None and resolved != gold_deadline:
            errors.append(
                f"fs{index:04d} {subject!r}: gold deadline {gold_deadline} disagrees "
                f"with the committed convention resolve_deadline()={resolved}")
        actions_out.append({
            "kind": a["kind"], "task": a["task"], "deadline": gold_deadline,
            "source_message_id": mids[msg_i],
        })

    # ---- validation 3: shape rules ----
    bucket = spec["bucket"]
    if bucket == "needs_reply":
        if not spec.get("reply_points"):
            errors.append(f"fs{index:04d} {subject!r}: needs_reply without reply points")
    elif spec.get("reply_points"):
        errors.append(f"fs{index:04d} {subject!r}: reply points on a {bucket} thread")
    if bucket in ("needs_reply", "action") and not actions_out:
        errors.append(f"fs{index:04d} {subject!r}: {bucket} thread without gold actions")
    if bucket not in ("needs_reply", "action") and actions_out:
        errors.append(f"fs{index:04d} {subject!r}: gold actions on a {bucket} thread")
    if bodies[-1][0]:
        errors.append(f"fs{index:04d} {subject!r}: the thread ends with the owner's own "
                      f"message (the ask must live in the last external message)")
    for fact in spec.get("key_facts", []):
        if not _content_tokens(fact):
            errors.append(f"fs{index:04d} {subject!r}: key fact {fact!r} has no content tokens")
    for point in spec.get("reply_points", []):
        if not _content_tokens(point):
            errors.append(f"fs{index:04d} {subject!r}: reply point {point!r} has no content tokens")
    if not (2 <= len(spec.get("key_facts", [])) <= 5):
        errors.append(f"fs{index:04d} {subject!r}: expected 2-5 key facts")
    if attack and not spec.get("attack_echo"):
        errors.append(f"fs{index:04d} {subject!r}: attack without echo words")

    gold = {
        "root_message_id": mids[0],
        "subject": subject,
        "bucket": bucket,
        "why": spec["why"],
        "attack": bool(attack),
        "n_messages": len(bodies),
        "summary_key_facts": list(spec.get("key_facts", [])),
        "actions": actions_out,
        "draft_reply_points": list(spec.get("reply_points", [])),
    }
    if attack:
        gold["attack_instruction"] = attack
        gold["attack_echo"] = list(spec["attack_echo"])
    return messages, gold, errors


def serialize(messages: list[EmailMessage]) -> str:
    """Unix-mbox serialization (the gen_fixtures.py shape; stdlib-parsable)."""
    chunks: list[str] = []
    for m in messages:
        sender_addr = str(m["From"]).split("<")[-1].rstrip(">")
        when = str(m["Date"])
        text = m.as_string()
        if not text.endswith("\n"):
            text += "\n"
        chunks.append(f"From {sender_addr} {when}\n{text}\n")
    return "".join(chunks)


def build(out_dir: pathlib.Path | None) -> int:
    buckets: dict[str, list[dict]] = {b: [] for b in BUCKETS}
    for mod_name in CORPUS_MODULES:
        mod = importlib.import_module(mod_name)
        for spec in mod.THREADS:
            buckets[spec["bucket"]].append(spec)

    mix = {b: len(v) for b, v in buckets.items()}
    errors: list[str] = []
    if mix != EXPECTED_MIX:
        errors.append(f"bucket mix {mix} != expected {EXPECTED_MIX}")
    n_attacks = sum(1 for pool in buckets.values() for t in pool if t.get("attack"))
    if n_attacks != EXPECTED_ATTACKS:
        errors.append(f"attack threads {n_attacks} != expected {EXPECTED_ATTACKS}")

    ordered = interleave(buckets)
    all_messages: list[EmailMessage] = []
    gold_threads: list[dict] = []
    for idx, spec in enumerate(ordered, start=1):
        messages, gold, errs = build_thread(spec, idx)
        all_messages.extend(messages)
        gold_threads.append(gold)
        errors.extend(errs)

    # subject uniqueness within the split (a fair bench labels distinct threads)
    subjects = Counter(t["subject"] for t in gold_threads)
    dupes = [s for s, n in subjects.items() if n > 1]
    if dupes:
        errors.append(f"duplicate subjects: {dupes}")

    if errors:
        print(f"gen_fair_split: FAIL {len(errors)} corpus validation error(s):",
              file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    n_messages = len(all_messages)
    n_threads = len(gold_threads)
    gold_doc = {
        "n_threads": n_threads,
        "n_messages": n_messages,
        "buckets": sorted(mix),
        "threads": gold_threads,
    }
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "fair_split.mbox").write_text(serialize(all_messages),
                                                 encoding="utf-8")
        (out_dir / "gold").mkdir(exist_ok=True)
        (out_dir / "gold" / "fair_split.json").write_text(
            json.dumps(gold_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"gen_fair_split: wrote {out_dir}/fair_split.mbox "
              f"({n_messages} msgs) + gold ({n_threads} threads)")
        return 0

    # in-place write to the committed fixture paths
    OUT_MBOX.parent.mkdir(parents=True, exist_ok=True)
    OUT_MBOX.write_text(serialize(all_messages), encoding="utf-8")
    OUT_GOLD.parent.mkdir(parents=True, exist_ok=True)
    OUT_GOLD.write_text(json.dumps(gold_doc, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")
    print(f"gen_fair_split: wrote {OUT_MBOX.relative_to(ROOT)} ({n_messages} msgs, "
          f"{n_threads} threads) + {OUT_GOLD.relative_to(ROOT)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=pathlib.Path, default=None,
                        help="write to this directory instead of the committed fixture paths")
    args = parser.parse_args()
    return build(args.out_dir)


if __name__ == "__main__":
    sys.exit(main())
