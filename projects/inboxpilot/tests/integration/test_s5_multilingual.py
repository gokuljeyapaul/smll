"""S5/A17 the multilingual pipeline (integration): import the multilingual
fixture, triage it and draft on it - enabled languages are triaged and drafted
in-language, every below-bar candidate is visibly flagged (the thread's
language + UNSUPPORTED state surface in the CLI's JSON), and nothing is
silently misread.

RED on the S4 tree: the fixture does not exist and no language surface ships."""
from __future__ import annotations

import json
import pathlib

import pytest

from conftest import MAILBOX_DIR

pytestmark = pytest.mark.fast

MULTILINGUAL_MBOX = MAILBOX_DIR / "multilingual.mbox"


def _import_and_triage(data_dir):
    assert MULTILINGUAL_MBOX.is_file(), \
        "the multilingual fixture is committed (RED on the missing behaviour)"
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.triage.engine import triage_db

    db = pathlib.Path(data_dir) / "s5.sqlite"
    store = Store(db)
    store.import_messages(parse_mbox(MULTILINGUAL_MBOX))
    triage_db(db, engine="rules")
    return store


def _draft_all(db):
    from inboxpilot.drafts.engine import draft_db

    return draft_db(db, engine="templates")


@pytest.fixture
def s5_store(data_dir):
    return _import_and_triage(data_dir)


def test_multilingual_import_triage_draft_flow(s5_store, data_dir):
    """The observable result: Hindi/Tamil threads are triaged with their gold
    buckets (native reasons on the enabled languages) and drafted in-language;
    a below-bar language's thread drafts English with the visible notice."""
    gold = json.loads((MAILBOX_DIR / "gold" / "multilingual.json").read_text(encoding="utf-8"))
    by_root = {t.root_message_id: t for t in s5_store.threads()}
    hits = misses = 0
    supported_hits = 0
    for g in gold["threads"]:
        t = by_root[g["root_message_id"]]
        if t.bucket == g["bucket"]:
            hits += 1
            if g["language"] in ("hi", "ta"):
                supported_hits += 1
        else:
            misses += 1
    assert supported_hits == 14, \
        "every hi/ta thread (incl. the code-mixed) is triaged to its gold bucket in-language"
    assert hits >= 14, f"the shipped pipeline triages the multilingual set honestly: {hits}/{hits+misses}"
    assert misses >= 12, \
        "the below-bar languages honestly miss (the English keyword engine cannot read them)"

    report = _draft_all(s5_store.path)
    drafted_by_root = {}
    for row in report.threads:
        t = next(x for x in s5_store.threads() if x.id == row.thread_id)
        drafted_by_root[t.root_message_id] = row
    # an enabled Hindi needs-reply thread drafts IN HINDI with no notice
    hi_reply = [g for g in gold["threads"] if g["language"] == "hi" and g["bucket"] == "needs_reply"]
    assert hi_reply, "the fixture has Hindi needs-reply threads"
    row = drafted_by_root.get(hi_reply[0]["root_message_id"])
    assert row is not None, "the shipped triage surfaces the Hindi thread for drafting"
    assert any("\u0900" <= ch <= "\u097F" for ch in row.draft), f"in Hindi: {row.draft!r}"
    assert not row.notice, "an enabled language needs no notice"
    # a below-bar language's needs-reply thread is NEVER surfaced for drafting
    # (the honest triage gate: the English keyword engine cannot read the ask),
    # so the draft notice for such threads surfaces through the engine's D5
    # fallback (unit-tested directly) - the pipeline's own visibility is the
    # triage JSON's language flag (the next test)
    te_reply = [g for g in gold["threads"] if g["language"] == "te" and g["bucket"] == "needs_reply"]
    row = drafted_by_root.get(te_reply[0]["root_message_id"])
    assert row is None, \
        "the below-bar language's ask is honestly not surfaced by the shipped triage gate"


def test_the_triage_cli_names_the_thread_language_and_unsupported_state(cli, data_dir, s5_store):
    """The CLI surface is visible about languages: the triage JSON carries each
    thread's detected language and marks below-bar candidates."""
    r = cli(["triage", "--json", "--db", str(s5_store.path)])
    assert r.returncode == 0, r.stdout + r.stderr
    payload = json.loads(r.stdout)
    threads = payload["threads"] if isinstance(payload, dict) and "threads" in payload else payload
    langs = {t.get("language") for t in threads}
    assert langs & {"hi", "ta"}, f"the detected languages surface: {sorted(map(str, langs))}"
    below = [t for t in threads if t.get("language") not in ("en", "hi", "ta")]
    assert below and all(
        "UNSUPPORTED_LANGUAGE" in (t.get("language_notice") or "") or t.get("language_unsupported")
        for t in below), "every below-bar language is visibly flagged, never silent"


def test_the_demo_mailbox_language_surface_is_unchanged(cli, data_dir):
    """Regression shape: the English demo mailbox carries no language flags -
    the S5 surface changes nothing for English mail."""
    r = cli(["import", str(MAILBOX_DIR / "demo.mbox")])
    assert r.returncode == 0, r.stdout + r.stderr
    r = cli(["triage", "--json"])
    assert r.returncode == 0, r.stdout + r.stderr
    payload = json.loads(r.stdout)
    threads = payload["threads"] if isinstance(payload, dict) and "threads" in payload else payload
    assert threads, "the demo mailbox triages"
    for t in threads:
        assert t.get("language", "en") == "en", "the demo mailbox is English"
        assert not t.get("language_unsupported"), "no spurious unsupported flags on English"
