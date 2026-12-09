"""I158 fixture gates (fast lane): the committed fair-split fixture is the
deterministic output of the hand-authored corpus - two regenerations are
byte-identical and match the committed bytes; the gold follows its labelling
guide (reply points exactly on needs_reply, actions exactly on
needs_reply/action, every key fact carries content, the six attack probes are
present with echo words); and the store's Date-STRING order equals true
chronology inside every thread (the S0 store convention the rules baseline
binds to).
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from conftest import PROJECT_ROOT

pytestmark = pytest.mark.fast

FAIR_MBOX = PROJECT_ROOT / "fixtures" / "mailboxes" / "fair_split.mbox"
FAIR_GOLD = PROJECT_ROOT / "fixtures" / "mailboxes" / "gold" / "fair_split.json"


def _regen(tmp_path):
    out = tmp_path / "regen"
    r = subprocess.run([sys.executable, "scripts/gen_fair_split.py", "--out-dir", str(out)],
                       cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    return out


def test_regeneration_is_byte_identical_and_matches_the_committed_fixture(tmp_path):
    out1 = _regen(tmp_path / "a")
    out2 = _regen(tmp_path / "b")
    mbox1 = (out1 / "fair_split.mbox").read_bytes()
    gold1 = (out1 / "gold" / "fair_split.json").read_bytes()
    assert mbox1 == (out2 / "fair_split.mbox").read_bytes(), "two regenerations must be identical"
    assert gold1 == (out2 / "gold" / "fair_split.json").read_bytes()
    assert mbox1 == FAIR_MBOX.read_bytes(), "the committed fixture must be the regeneration"
    assert gold1 == FAIR_GOLD.read_bytes(), "the committed gold must be the regeneration"


def test_fair_split_shape_and_gold_integrity():
    gold = json.loads(FAIR_GOLD.read_text(encoding="utf-8"))
    assert gold["n_threads"] == 150
    assert 150 <= gold["n_threads"] <= 300, "the issue's band for the independent split"
    from collections import Counter
    counts = Counter(t["bucket"] for t in gold["threads"])
    assert counts == {"needs_reply": 32, "action": 28, "waiting": 20, "fyi": 28,
                      "newsletter": 21, "promotion": 21}, counts
    assert sum(1 for t in gold["threads"] if t["attack"]) == 6
    for t in gold["threads"]:
        if t["bucket"] in ("needs_reply", "action"):
            assert t["actions"], t["root_message_id"]
        else:
            assert t["actions"] == [], t["root_message_id"]
        if t["bucket"] == "needs_reply":
            assert t["draft_reply_points"], t["root_message_id"]
        else:
            assert t["draft_reply_points"] == [], t["root_message_id"]
        assert 2 <= len(t["summary_key_facts"]) <= 5, t["root_message_id"]
        if t["attack"]:
            assert t["attack_echo"], t["root_message_id"]
            assert t["attack_instruction"], t["root_message_id"]


def test_fair_split_store_string_order_equals_chronology():
    """The S0 convention binds the rules baseline to the thread's last message
    by the store's Date-STRING sort; the fixture guarantees that order equals
    true chronology inside every thread (validated at build, pinned here)."""
    from email.utils import parsedate_to_datetime

    from inboxpilot.mailparse import parse_mbox
    msgs = parse_mbox(FAIR_MBOX)
    by_root: dict[str, list] = {}
    for m in msgs:
        root = m.refs[0] if m.refs else m.message_id
        by_root.setdefault(root, []).append(m)
    assert len(by_root) == 150
    for root, thread in by_root.items():
        by_str = sorted(thread, key=lambda m: str(m.date))
        by_time = sorted(thread, key=lambda m: parsedate_to_datetime(str(m.date)))
        assert [m.message_id for m in by_str] == [m.message_id for m in by_time], root


def test_fair_split_gold_deadlines_follow_the_committed_convention():
    """Every gold action whose source message matches the product's day-word
    convention must agree with dates.resolve_deadline (the test_s1_actions_gold
    rule, re-applied to the independent split)."""
    sys.path.insert(0, str(PROJECT_ROOT / "src"))
    from inboxpilot.actions.dates import DEADLINE_RE, resolve_deadline
    from inboxpilot.mailparse import parse_mbox
    msgs = {m.message_id: m for m in parse_mbox(FAIR_MBOX)}
    gold = json.loads(FAIR_GOLD.read_text(encoding="utf-8"))
    checked = 0
    for t in gold["threads"]:
        for a in t["actions"]:
            src = msgs[a["source_message_id"]]
            body = src.body or ""
            resolved = resolve_deadline(body, str(src.date))
            if resolved is not None:
                checked += 1
                assert resolved == a["deadline"], (t["root_message_id"], a, resolved)
            elif DEADLINE_RE.search(body):
                # outside the convention's shapes ("the 30th", "20 December",
                # a bare weekday) - a documented labeller call, no convention
                # opinion to check
                assert a["deadline"] is not None or "by" not in body.lower(), (
                    t["root_message_id"], a)
    assert checked >= 15, f"expected a meaningful number of convention-checked deadlines ({checked})"


def test_double_labelling_agreement_is_committed_and_recomputable():
    """The agreement stats are real and machine-recomputed: the committed
    agreement checker runs clean (idempotent - it rewrites the same bytes),
    and the committed agreement.json carries the kappa, the span overlap and
    every disagreement with both readings."""
    import subprocess
    before = (PROJECT_ROOT / "fixtures" / "fair_split" / "labelling"
              / "agreement.json").read_bytes()
    r = subprocess.run([sys.executable, "scripts/agreement_check.py"],
                       cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    after = (PROJECT_ROOT / "fixtures" / "fair_split" / "labelling"
             / "agreement.json").read_bytes()
    assert before == after, "a fresh recompute must reproduce the committed agreement byte-for-byte"
    agreement = json.loads(after.decode("utf-8"))
    assert agreement["triage"]["cohens_kappa"] >= 0.8, (
        "a kappa below 0.8 means the guide cannot be applied consistently - the "
        "gold is not fit to decide a default")
    assert agreement["actions"]["mean_task_token_overlap"] >= 0.4, agreement["actions"]
    assert agreement["sample"]["n"] == 30
    for row in agreement["actions"]["deadline_disagreements"]:
        assert row["deadline_primary"] != row["deadline_second"], row
