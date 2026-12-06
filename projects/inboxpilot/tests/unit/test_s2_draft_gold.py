"""A08/S2 gold labels: every needs_reply thread carries its draft reply points
(spans of the last message's ask), no other bucket does; the S2 labels are
derived POST-construction from the same rng stream, so two --out-dir runs are
byte-identical (the no-RNG-consumption control, the S1 lesson) and the
regenerated gold matches the committed gold except for the S2 additions."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from conftest import GOLD, PROJECT_ROOT

pytestmark = pytest.mark.fast


def _out_dir_run(tmp_path):
    out = tmp_path / "regen"
    r = subprocess.run([sys.executable, "scripts/gen_fixtures.py", "--out-dir", str(out)],
                       cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    return out


def test_gold_carries_s2_draft_labels(demo_gold, eval_gold):
    for name, gold in (("demo", demo_gold), ("eval600", eval_gold)):
        nr = [t for t in gold["threads"] if t["bucket"] == "needs_reply"]
        assert nr, f"{name}: the fixture set must contain needs_reply threads"
        for t in nr:
            points = t.get("draft_reply_points")
            assert isinstance(points, list) and 1 <= len(points) <= 2, (name, t["root_message_id"], points)
        others = [t for t in gold["threads"] if t["bucket"] != "needs_reply"]
        for t in others:
            assert t.get("draft_reply_points", []) == [], (name, t["root_message_id"])


def test_draft_reply_points_are_spans_of_the_last_message(demo_gold, eval_gold):
    """Every reply point is drawn from the thread's own text (the gold IS the
    construction - the fixture-honesty rule re-applied for S2)."""
    from inboxpilot.mailparse import parse_mbox
    from conftest import DEMO_MBOX, EVAL_MBOX

    for mbox, gold in ((DEMO_MBOX, demo_gold), (EVAL_MBOX, eval_gold)):
        msgs = {m.message_id: m for m in parse_mbox(mbox)}
        for t in gold["threads"]:
            points = t.get("draft_reply_points") or []
            if not points:
                continue
            last_id = (t["actions"][0]["source_message_id"]
                       if t["actions"] else None)
            assert last_id, t
            last = msgs[last_id]
            for p in points:
                assert p in (last.body or ""), (t["root_message_id"], p)


def test_s2_labels_consume_no_rng_two_runs_byte_identical(tmp_path):
    out1 = _out_dir_run(tmp_path)
    out2 = _out_dir_run(tmp_path)
    for name in ("demo.mbox", "eval600.mbox", "gold/demo.json", "gold/eval600.json"):
        a = (out1 / name).read_bytes()
        b = (out2 / name).read_bytes()
        assert a == b, f"two seeded runs differ in {name} - the rng stream moved"


def test_regen_matches_committed_gold_and_semantic_mbox(tmp_path):
    """The regenerated mailbox is IDENTICAL to the committed .mbox up to email
    library header folding (a measured host drift - see gen_fixtures' docstring);
    the parsed messages (ids, subjects, senders, bodies) and the gold labels
    must match exactly. The committed bytes are never rewritten by a run."""
    out = _out_dir_run(tmp_path)
    from inboxpilot.mailparse import parse_mbox

    for name in ("demo", "eval600"):
        committed = json.loads(GOLD[name].read_text(encoding="utf-8"))
        regen = json.loads((out / "gold" / f"{name}.json").read_text(encoding="utf-8"))
        assert committed == regen, f"regenerated {name} gold differs from the committed gold"

        a = parse_mbox(PROJECT_ROOT / "fixtures" / "mailboxes" / f"{name}.mbox")
        b = parse_mbox(out / f"{name}.mbox")
        key = lambda m: (  # noqa: E731
            m.message_id, m.subject, m.sender, m.sender_addr, m.recipient, m.date, m.body)
        assert [key(m) for m in a] == [key(m) for m in b], \
            f"regenerated {name}.mbox differs beyond header folding"
