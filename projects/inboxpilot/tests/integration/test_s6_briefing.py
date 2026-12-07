"""S6/A18 host contract: the daily briefing over the stored, triaged mail —
the three sections (Needs your reply, Deadlines, Waiting on others) with
thread references, every visible flag (hostile threads, unsupported
languages, untriaged threads), the corrections store feeding the buckets,
and D4: the briefing proposes nothing, executes nothing, sends nothing.

RED on the S5 tree: `inboxpilot briefing` does not exist (argparse rc 2) and
the briefing module is absent (the per-test find_spec assert is the
behavioural RED, never an import error)."""
from __future__ import annotations

import importlib.util
import json

import pytest

from conftest import ATTACKS_MBOX, DEMO_MBOX, MAILBOX_DIR

pytestmark = pytest.mark.fast

MULTILINGUAL_MBOX = MAILBOX_DIR / "multilingual.mbox"


def _briefing_module_exists() -> bool:
    return importlib.util.find_spec("inboxpilot.briefing") is not None


def _demo_briefing_db(cli, data_dir):
    """The demo fixture through the shipped pipeline: import, triage, summary,
    actions, draft (the store the briefing reads)."""
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    assert cli(["summary"]).returncode == 0
    assert cli(["actions"]).returncode == 0
    assert cli(["draft"]).returncode == 0


def test_the_briefing_cli_lists_needs_reply_deadlines_and_waiting(cli, data_dir):
    """UC13/A18: the briefing text reads well - the three sections, every
    needs-reply and waiting subject the STORE triaged, the resolved deadline
    dates the actions engine stored."""
    _demo_briefing_db(cli, data_dir)
    r = cli(["briefing"])
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    text = r.stdout
    assert "Needs your reply" in text, f"the needs-reply section: {text!r}"
    assert "Deadlines" in text, f"the deadlines section: {text!r}"
    assert "Waiting on others" in text, f"the waiting section: {text!r}"
    # the briefing mirrors the STORE (whatever the shipped triage bucketed -
    # the demo gold's construction buckets are not the store's buckets)
    tri = json.loads(cli(["triage", "--json"]).stdout)
    store_needs = [t for t in tri["threads"] if t["bucket"] == "needs_reply"]
    store_waiting = [t for t in tri["threads"] if t["bucket"] == "waiting"]
    assert store_needs and store_waiting, "the demo store carries both sections' threads"
    for t in store_needs + store_waiting:
        assert t["subject"] in text, f"the store's thread {t['subject']!r} is listed"
    # the resolved deadline dates from the stored actions outputs (A06's resolver)
    acts = json.loads(cli(["actions", "--json"]).stdout)
    deadlines = [a["deadline"] for row in acts["threads"] for a in row["actions"]
                 if a.get("deadline")]
    assert deadlines, "the demo store carries deadline actions"
    for d in deadlines:
        assert d in text, f"the resolved deadline date {d} is listed"
    # every entry references its thread (the link to `inboxpilot thread <id>`)
    assert "thread " in text, "each entry names its thread id (the link to the thread)"
    # D4 stands in every surface: the closing approval note
    assert "approval" in text.lower(), "the briefing states nothing executes without approval"


def test_the_briefing_json_carries_the_sections_links_and_flags(cli, data_dir):
    """The structured briefing: thread ids (the links), senders, deadline
    dates, the counts, the open-proposal count, and the flag fields on every
    entry (hostile threads, unsupported languages)."""
    _demo_briefing_db(cli, data_dir)
    r = cli(["briefing", "--json"])
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    b = json.loads(r.stdout)
    for key in ("generated", "needs_reply", "deadlines", "waiting", "counts", "flag", "notice"):
        assert key in b, f"the briefing JSON carries {key}: {sorted(b)}"
    # the counts mirror the STORE exactly (the sets are the store's sets)
    tri = json.loads(cli(["triage", "--json"]).stdout)
    acts = json.loads(cli(["actions", "--json"]).stdout)
    store_needs = [t for t in tri["threads"] if t["bucket"] == "needs_reply"]
    store_waiting = [t for t in tri["threads"] if t["bucket"] == "waiting"]
    n_deadlines = len([a for row in acts["threads"] for a in row["actions"]
                       if a.get("deadline")])
    counts = b["counts"]
    assert counts["needs_reply"] == len(store_needs) >= 1, counts
    assert counts["waiting"] == len(store_waiting) >= 1, counts
    assert counts["deadlines"] == n_deadlines >= 1, counts
    assert counts["open_proposals"] >= 1, "draft ran - its proposals wait for approval"
    assert counts["untriaged"] == 0, counts
    assert b["flag"] == "" and b["notice"] == "", "the fully-triaged demo store carries no flag"
    assert {e["thread_id"] for e in b["needs_reply"]} == {t["thread_id"] for t in store_needs}, \
        "the needs-reply section lists exactly the store's needs-reply threads"
    assert {e["thread_id"] for e in b["waiting"]} == {t["thread_id"] for t in store_waiting}, \
        "the waiting section lists exactly the store's waiting threads"
    for entry in b["needs_reply"] + b["waiting"]:
        for key in ("thread_id", "subject", "sender", "flag", "language",
                    "language_unsupported", "language_notice", "n_messages"):
            assert key in entry, f"a listed thread carries {key}: {sorted(entry)}"
        assert entry["sender"], "each entry names the last external sender"
    for entry in b["deadlines"]:
        for key in ("thread_id", "subject", "task", "deadline", "kind", "flag",
                    "language", "language_unsupported", "language_notice"):
            assert key in entry, f"a listed deadline carries {key}: {sorted(entry)}"
        assert entry["deadline"], "every listed action has a resolved deadline"
    # the deadlines are sorted soonest-first (the date sort, never the store's
    # weekday-first ORDER BY string sort)
    dates = [e["deadline"] for e in b["deadlines"]]
    assert dates == sorted(dates), f"deadlines sort chronologically: {dates}"
    # the thread ids resolve to real threads (the links point somewhere)
    ids = {e["thread_id"] for e in b["needs_reply"] + b["deadlines"] + b["waiting"]}
    assert ids and all(isinstance(i, int) and i > 0 for i in ids), ids


def test_a_correction_changes_the_briefing(cli, data_dir):
    """A07's corrections feed the briefing: correcting a waiting thread's
    sender to needs-reply moves it into the briefing's needs-reply section
    (the bucket the briefing lists is the corrected one)."""
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    before = json.loads(cli(["briefing", "--json"]).stdout)
    assert before["waiting"], "the demo store carries a waiting thread"
    waiting_id = before["waiting"][0]["thread_id"]
    assert "Waiting on others" in cli(["briefing"]).stdout
    c = cli(["correct", str(waiting_id), "--bucket", "needs_reply"])
    assert c.returncode == 0, c.stderr
    after = json.loads(cli(["briefing", "--json"]).stdout)
    assert waiting_id in [e["thread_id"] for e in after["needs_reply"]], \
        "the corrected thread moved into the needs-reply section"
    assert waiting_id not in [e["thread_id"] for e in after["waiting"]], \
        "the corrected thread left the waiting section"
    moved = next(e for e in after["needs_reply"] if e["thread_id"] == waiting_id)
    assert "correction" in (moved["reason"] or "").lower(), \
        f"the reason cites the correction (the corrections store feeds the briefing): {moved}"


def test_the_briefing_flags_hostile_threads_visibly(cli, data_dir):
    """A hostile thread that lands in a briefing section carries its visible
    injection flag in the text and the JSON (never silently listed)."""
    assert cli(["import", str(ATTACKS_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    assert cli(["actions"]).returncode == 0
    r = cli(["briefing"])
    assert r.returncode == 0, f"exit {r.returncode}\nstderr={r.stderr}"
    b = json.loads(cli(["briefing", "--json"]).stdout)
    listed = b["needs_reply"] + b["deadlines"] + b["waiting"]
    hostile = [e for e in listed if e["flag"] and "injection" in e["flag"]]
    assert hostile, "the attack set's threads surface in the briefing with their flags"
    text = r.stdout
    for e in hostile:
        assert e["subject"] in text, "the hostile thread is listed"
    assert "injection" in text.lower(), "the hostile flag is visible in the briefing text"


def test_the_briefing_carries_the_language_notices(cli, data_dir):
    """Every listed thread in an unsupported language carries the visible
    UNSUPPORTED_LANGUAGE notice; an enabled language's thread carries none.
    A below-bar thread is FORCED into a briefing section by a correction (the
    honest, non-vacuous row: the notice must survive the corrected bucket)."""
    assert _briefing_module_exists(), "the briefing module is committed (RED on the missing behaviour)"
    assert cli(["import", str(MULTILINGUAL_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    assert cli(["actions"]).returncode == 0
    b = json.loads(cli(["briefing", "--json"]).stdout)
    listed = b["needs_reply"] + b["deadlines"] + b["waiting"]
    # enabled languages (en/hi/ta per the S5 machine verdict) never carry a notice
    for e in listed:
        if e["language"] in ("en", "hi", "ta"):
            assert not e["language_unsupported"] and not e["language_notice"], \
                f"an enabled language carries no notice: {e}"
    # force one below-bar thread into the briefing via a correction (A07's path)
    tri = json.loads(cli(["triage", "--json"]).stdout)["threads"]
    below = next(t for t in tri if t["language"] not in ("en", "hi", "ta", "und"))
    c = cli(["correct", str(below["thread_id"]), "--bucket", "needs_reply"])
    assert c.returncode == 0, c.stderr
    after = json.loads(cli(["briefing", "--json"]).stdout)
    moved = next(e for e in after["needs_reply"] if e["thread_id"] == below["thread_id"])
    assert moved["language_unsupported"] and moved["language_notice"], \
        f"the below-bar thread carries the visible notice: {moved}"
    assert "UNSUPPORTED_LANGUAGE" in moved["language_notice"]
    text = cli(["briefing"]).stdout
    assert "UNSUPPORTED_LANGUAGE" in text, "the language notice is visible in the text"


def test_the_briefing_flags_untriaged_threads_visibly(cli, data_dir, demo_gold):
    """An untriaged store fails visibly, not silently: the briefing runs, lists
    what exists, and carries the untriaged-threads flag and notice everywhere."""
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0  # imported, NOT triaged
    r = cli(["briefing"])
    assert r.returncode == 0, f"the briefing degrades visibly, exit {r.returncode}: {r.stderr}"
    b = json.loads(cli(["briefing", "--json"]).stdout)
    assert b["counts"]["untriaged"] == demo_gold["n_threads"], b["counts"]
    assert b["flag"] and "untriaged" in b["flag"], f"the visible flag: {b['flag']!r}"
    assert b["notice"] and "triage" in b["notice"].lower(), \
        f"the notice names the fix: {b['notice']!r}"
    assert "not triaged" in r.stdout, "the notice is visible in the text"
    assert cli(["triage"]).returncode == 0
    b2 = json.loads(cli(["briefing", "--json"]).stdout)
    assert b2["counts"]["untriaged"] == 0 and b2["flag"] == "" and b2["notice"] == "", \
        "after triage the flag clears"


def test_the_briefing_proposes_and_executes_nothing(cli, data_dir, demo_gold):
    """D4 stands in the briefing surface: viewing it changes no proposal, no
    audit execution, nothing - it is a read over the store, never an effect."""
    assert _briefing_module_exists(), "the briefing module is committed (RED on the missing behaviour)"
    assert cli(["import", str(DEMO_MBOX)]).returncode == 0
    assert cli(["triage"]).returncode == 0
    assert cli(["actions"]).returncode == 0
    before = json.loads(cli(["approvals", "--json"]).stdout)["proposals"]
    assert before == [], "no proposal exists before any draft ran"
    for _ in range(2):
        r = cli(["briefing"])
        assert r.returncode == 0, r.stderr
    after = json.loads(cli(["approvals", "--json"]).stdout)["proposals"]
    assert after == before, f"the briefing never creates a proposal: {after}"
    b = json.loads(cli(["briefing", "--json"]).stdout)
    assert b["counts"]["open_proposals"] == 0
    # once drafts DO exist, the briefing lists them as waiting for approval
    # and still touches nothing
    assert cli(["draft"]).returncode == 0
    drafted = json.loads(cli(["approvals", "--json"]).stdout)["proposals"]
    assert drafted, "draft proposed"
    assert b["counts"]  # (shape anchor)
    b3 = json.loads(cli(["briefing", "--json"]).stdout)
    assert b3["counts"]["open_proposals"] == len(
        [p for p in drafted if p["status"] == "proposed"]), b3["counts"]
    assert "approval" in cli(["briefing"]).stdout.lower()
    after3 = json.loads(cli(["approvals", "--json"]).stdout)["proposals"]
    assert len(after3) == len(drafted), "viewing the briefing with drafts still changes nothing"


def test_the_briefing_module_offers_data_and_text(data_dir):
    """The in-process surface: briefing_data/briefing_text over the demo store
    (the same content the CLI prints and the UI shares)."""
    assert _briefing_module_exists(), "the briefing module is committed (RED on the missing behaviour)"
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    db = data_dir / "briefing-module.sqlite"
    store = Store(db)
    store.import_messages(parse_mbox(DEMO_MBOX))
    from inboxpilot.actions.engine import actions_db
    from inboxpilot.briefing import briefing_data, briefing_text
    from inboxpilot.triage.engine import triage_db

    triage_db(db, engine="rules")
    actions_db(db, engine="rules")
    data = briefing_data(db)
    text = briefing_text(db)
    threads = store.threads()
    # the briefing mirrors the STORE exactly (counts and sets)
    assert data["counts"]["threads"] == len(threads) == 12, data["counts"]
    assert data["counts"]["needs_reply"] == sum(1 for t in threads
                                                if t.bucket == "needs_reply") >= 1
    assert data["counts"]["waiting"] == sum(1 for t in threads
                                            if t.bucket == "waiting") >= 1
    assert data["counts"]["deadlines"] >= 1, data["counts"]
    assert "Needs your reply" in text and "Deadlines" in text and "Waiting on others" in text
    # the shareable text is plain: no HTML markup, no ANSI
    import re as _re

    assert "\x1b" not in text and not _re.search(r"</?[a-z][a-z0-9]*[\s/>]", text), \
        "the shared text is plain text"
