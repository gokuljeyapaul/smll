"""S1 e2e: the slice's observable result - `inboxpilot thread <id>` shows a faithful
summary and extracted actions with dates (A05/A06); `summary` / `actions` batch over
the store; a user's bucket correction changes later triage for that sender (A07)."""
from __future__ import annotations

import json
import re

import pytest

from conftest import DEMO_MBOX, OWNER_ADDR

pytestmark = pytest.mark.fast

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _import_demo(cli):
    r = cli(["import", str(DEMO_MBOX)])
    assert r.returncode == 0, r.stderr
    return r


def _store():
    from inboxpilot.config import default_db
    from inboxpilot.store import Store

    return Store(default_db())


def test_thread_command_shows_summary_and_actions(cli, data_dir):
    _import_demo(cli)
    r = cli(["thread", "2", "--json"])
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    out = json.loads(r.stdout)
    assert out["thread_id"] == 2
    assert out["root_message_id"]
    assert isinstance(out["summary"], str) and len(out["summary"]) >= 20
    assert isinstance(out["actions"], list)
    assert out["summary_engine"] in {"extractive", "slm"}
    assert out["actions_engine"] in {"rules", "slm"}
    text = cli(["thread", "2"]).stdout
    assert "Summary:" in text and "Actions:" in text, text


def test_actions_have_resolved_absolute_dates(cli, data_dir):
    """A06: extracted deadlines are absolute ISO dates resolved against the
    message's sent time and timezone, not 'by Thursday' strings."""
    _import_demo(cli)
    r = cli(["actions", "--json"])
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert len(out["threads"]) == 12
    kinds = {a["kind"] for t in out["threads"] for a in t["actions"]}
    assert "reply" in kinds, "a needs_reply thread must yield a reply action"
    assert "task" in kinds, "an action thread must yield a task action"
    deadlines = [a["deadline"] for t in out["threads"] for a in t["actions"] if a["deadline"]]
    assert deadlines and all(ISO_DATE.match(d) for d in deadlines), deadlines
    # every action carries the id of the message it came from (traceability)
    for t in out["threads"]:
        for a in t["actions"]:
            assert a["source_message_id"].startswith("<"), a


def test_summary_covers_every_demo_thread(cli, data_dir, demo_gold):
    _import_demo(cli)
    r = cli(["summary", "--json"])
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert len(out["threads"]) == demo_gold["n_threads"]
    assert all(t["summary"].strip() for t in out["threads"])


def test_thread_rejects_unknown_id(cli, data_dir):
    _import_demo(cli)
    r = cli(["thread", "999"])
    assert r.returncode == 1
    assert "no thread" in r.stderr.lower()


def test_correction_changes_later_triage_for_that_sender(cli, data_dir):
    """A07: correcting one thread's bucket for its sender changes later triage
    for every thread of that same sender, visibly (engine + reason)."""
    _import_demo(cli)
    store = _store()
    by_sender: dict[str, list[int]] = {}
    for t in store.threads():
        msgs = store.thread_messages(t.id)
        ext = next((m for m in msgs if OWNER_ADDR.lower() not in (m.sender_addr or "").lower()), None)
        if ext is not None:
            from inboxpilot.textutil import bare_address

            by_sender.setdefault(bare_address(ext.sender_addr), []).append(t.id)
    pair = next((ids for ids in by_sender.values() if len(ids) >= 2), None)
    assert pair, "the demo mailbox must contain two threads from one sender"
    first, other = pair[0], pair[1]

    r = cli(["triage", "--json"])
    assert r.returncode == 0, r.stderr
    before = {t["thread_id"]: t for t in json.loads(r.stdout)["threads"]}
    target = next(b for b in ("needs_reply", "action", "waiting", "fyi", "newsletter", "promotion")
                 if b not in {before[first]["bucket"], before[other]["bucket"]})

    r = cli(["correct", str(first), "--bucket", target])
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"

    r = cli(["triage", "--json"])
    assert r.returncode == 0, r.stderr
    after = {t["thread_id"]: t for t in json.loads(r.stdout)["threads"]}
    assert after[first]["bucket"] == target, after[first]
    assert after[other]["bucket"] == target, (
        f"a correction for the sender must change later triage for that sender: {after[other]}")
    assert "correction" in after[other]["reason"].lower(), after[other]
    assert after[other]["engine"] == "corrections", after[other]


def test_correction_refuses_unknown_bucket_and_thread(cli, data_dir):
    _import_demo(cli)
    r = cli(["correct", "1", "--bucket", "not-a-bucket"])
    assert r.returncode == 1
    assert "bucket" in r.stderr.lower()
    r = cli(["correct", "999", "--bucket", "fyi"])
    assert r.returncode == 1
    assert "no thread" in r.stderr.lower()
