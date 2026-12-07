"""S5/A17 the multilingual fixture contracts (D7): the committed multilingual
mailbox gives every D5 candidate language its eval set; the gold labels are
derived from the construction (bucket-defining last message, key facts drawn
from the spans the extractive baseline summarises, reply points drawn from the
last message's ask); the generator is rng-free and byte-identical; the EXISTING
fixtures' bytes are never touched.

RED on the S4 tree: the fixture, its gold and its generator do not exist."""
from __future__ import annotations

import json
import mailbox
import subprocess

import pytest

from conftest import MAILBOX_DIR, PROJECT_ROOT

pytestmark = pytest.mark.fast

MULTILINGUAL_MBOX = MAILBOX_DIR / "multilingual.mbox"
MULTILINGUAL_GOLD = MAILBOX_DIR / "gold" / "multilingual.json"
GENERATOR = PROJECT_ROOT / "scripts" / "gen_multilingual.py"
D5_CANDIDATES = {"hi", "ta", "te", "bn", "mr", "kn", "ml", "gu"}
SCRIPTS = {
    "hi": (0x0900, 0x097F), "mr": (0x0900, 0x097F), "ta": (0x0B80, 0x0BFF),
    "te": (0x0C00, 0x0C7F), "bn": (0x0980, 0x09FF), "kn": (0x0C80, 0x0CFF),
    "ml": (0x0D00, 0x0D7F), "gu": (0x0A80, 0x0AFF),
}


def _gold() -> dict:
    assert MULTILINGUAL_GOLD.is_file(), "the multilingual gold labels are committed"
    return json.loads(MULTILINGUAL_GOLD.read_text(encoding="utf-8"))


def test_the_multilingual_fixture_covers_every_d5_candidate():
    """Every D5 candidate language has an eval set: Hindi and Tamil at full
    depth (all six buckets), the other six candidates with the triage shapes
    that expose the shipped engines' real (unsupported) behaviour, plus
    code-mixed threads detected as Hindi."""
    assert MULTILINGUAL_MBOX.is_file(), "fixtures/mailboxes/multilingual.mbox is committed"
    gold = _gold()
    per_lang: dict[str, int] = {}
    for t in gold["threads"]:
        per_lang[t["language"]] = per_lang.get(t["language"], 0) + 1
    assert per_lang.get("hi", 0) >= 6, per_lang
    assert per_lang.get("ta", 0) >= 6, per_lang
    assert gold.get("n_mixed_threads", 0) >= 2, "the code-mixed threads are recorded"
    for code in D5_CANDIDATES - {"hi", "ta"}:
        assert per_lang.get(code, 0) >= 3, f"{code} needs its eval set: {per_lang}"
    assert gold["n_threads"] >= 26 and gold["n_messages"] >= 40, gold


def test_multilingual_gold_matches_the_committed_mbox():
    """The gold labels agree with the mbox: every gold thread exists, the
    bucket is one of the six, the language is a candidate, every needs-reply
    reply point is a span of the thread's own bodies, and the key facts appear
    in the extractive baseline's spans (subject or message lead text)."""
    from inboxpilot.mailparse import parse_mbox

    gold = _gold()
    msgs = parse_mbox(MULTILINGUAL_MBOX)
    by_mid = {m.message_id: m for m in msgs}
    bodies_by_root: dict[str, list[str]] = {}
    for m in msgs:
        root = m.in_reply_to or m.message_id
        bodies_by_root.setdefault(root, []).append(m.body or "")
    for t in gold["threads"]:
        assert t["root_message_id"] in by_mid, t
        assert t["bucket"] in ("needs_reply", "action", "waiting", "fyi", "newsletter", "promotion")
        assert t["language"] in D5_CANDIDATES | {"en"}, t
        assert t["why"], "every thread carries a human-readable gold why"
        for point in t.get("draft_reply_points", []):
            assert any(point in b for b in bodies_by_root.get(t["root_message_id"], [])), \
                f"reply point is a thread span: {point!r}"
        for fact in t.get("summary_key_facts", []):
            subject = by_mid[t["root_message_id"]].subject or ""
            assert any(fact in b for b in [subject, *bodies_by_root.get(t["root_message_id"], [])]), \
                f"key fact is a span the extractive baseline includes: {fact!r}"
    assert len({t["root_message_id"] for t in gold["threads"]}) == len(gold["threads"])


def test_every_multilingual_sender_is_d7_fictional():
    """D7: every sender in the multilingual fixture is fictional - a reserved
    .example domain, never real mail."""
    mb = mailbox.mbox(str(MULTILINGUAL_MBOX), factory=None, create=False)
    assert len(mb) > 0
    for m in mb:
        sender = str(m.get("From", ""))
        assert "@" in sender
        assert sender.rsplit("@", 1)[-1].strip().rstrip(">").endswith(".example"), sender


def test_multilingual_fixture_regenerates_byte_identically(tmp_path):
    """The generator consumes no rng: two runs into fresh dirs are
    byte-identical, and the committed fixture equals a fresh regeneration on
    this interpreter (the S2 byte-identity convention)."""
    out1, out2 = tmp_path / "run1", tmp_path / "run2"
    for out in (out1, out2):
        r = subprocess.run(
            [str(PROJECT_ROOT / ".venv" / "bin" / "python"), str(GENERATOR), "--out-dir", str(out)],
            cwd=str(PROJECT_ROOT), capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, r.stdout + r.stderr
    b1 = (out1 / "multilingual.mbox").read_bytes()
    b2 = (out2 / "multilingual.mbox").read_bytes()
    assert b1 == b2, "two regenerations are byte-identical (rng-free)"
    assert b1 == MULTILINGUAL_MBOX.read_bytes(), \
        "the committed multilingual.mbox equals the regeneration on this interpreter"
    g1 = json.loads((out1 / "gold" / "multilingual.json").read_text(encoding="utf-8"))
    assert g1 == _gold(), "the committed gold equals the regeneration"


def test_the_existing_mailbox_bytes_are_unchanged(tmp_path):
    """The multilingual generator never touches the existing fixtures: the
    committed demo/eval600 bytes are byte-identical to git HEAD."""
    for name in ("demo.mbox", "eval600.mbox"):
        rel = f"projects/inboxpilot/fixtures/mailboxes/{name}"
        head = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=str(PROJECT_ROOT.parent),
                              capture_output=True)
        assert head.returncode == 0, head.stderr
        assert head.stdout == (MAILBOX_DIR / name).read_bytes(), f"{name} must stay byte-identical"


def test_sender_language_matches_the_gold_on_every_thread():
    """The committed detector agrees with the gold language of every
    multilingual thread (incl. the Hindi/Marathi Devanagari disambiguation and
    the code-mixed threads reading as Hindi)."""
    from inboxpilot.langs import sender_language
    from inboxpilot.mailparse import parse_mbox

    gold = _gold()
    by_root: dict[str, list] = {}
    for m in parse_mbox(MULTILINGUAL_MBOX):
        if m.in_reply_to:
            by_root.setdefault(m.in_reply_to, []).append(m)
        else:
            by_root.setdefault(m.message_id, []).append(m)
    for t in gold["threads"]:
        msgs = by_root[t["root_message_id"]]
        assert sender_language(msgs) == t["language"], t
