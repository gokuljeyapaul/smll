"""I160 fast gates: extract-then-rewrite (issue #160).

The deterministic halves (select, assemble, guard) are pure and tested here
with a stub language model and a stub entailment judge. Stubs prove the
wiring and the refusals only, never model quality: quality comes from the
real-weights bench (tests/bench/test_i160_bench.py).

RED (owner's acceptance): a seeded hallucination - an output sentence that
is not entailed by the sentences it cites - must be refused through the
product's summary engine under engine='rewrite', and the guarded extractive
baseline ships, visibly flagged.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from conftest import DEMO_MBOX, OWNER_ADDR

pytestmark = pytest.mark.fast

SEEDED_HALLUCINATION = "Ann confirmed the vendor will refund the full 4,000 dollars on Monday."


def _mk(mid: str, sender_addr: str, body: str, date: str = "Fri, 10 Jul 2026 09:30:00 +0000",
        name: str = "Ann Example"):
    from inboxpilot.mailparse import ParsedMessage

    return ParsedMessage(
        message_id=mid, in_reply_to=None, refs=[], subject="Venue booking",
        sender=f"{name} <{sender_addr}>", sender_addr=sender_addr,
        recipient=f"Priya Nair <{OWNER_ADDR}>", date=date, body=body,
        has_list_unsubscribe=False)


THREAD = [
    _mk("<a1@x>", "ann@example.org",
        "Hi Priya,\n\nThe venue for the offsite is confirmed for the 14th of August. "
        "Could you send the final headcount by Friday? Lunch is included in the price.\n\nAnn"),
]


class _StubLM:
    """Stands in for LocalModel: returns a canned grammar-shaped answer."""

    def __init__(self, answer: dict) -> None:
        self.answer = answer
        self.calls: list[tuple[str, str]] = []

    def load(self) -> None:
        return None

    def chat(self, system: str, user: str, schema: dict, max_tokens: int) -> str:  # noqa: ARG002
        self.calls.append((system, user))
        return json.dumps(self.answer)


class _KeywordJudge:
    """Stub NLI: a hypothesis is 'entailed' only if every content word of it
    (len >= 5) appears in the premises. Deterministic; proves routing only."""

    def __init__(self) -> None:
        self.asked: list[tuple[list[str], str]] = []

    def supports(self, premises: list[str], hypothesis: str) -> bool:
        self.asked.append((premises, hypothesis))
        hay = " ".join(premises).lower()
        words = [w.strip(".,?!").lower() for w in hypothesis.split()]
        return all(w in hay for w in words if len(w) >= 5)


def _summary_model(answer: dict, judge=None):
    from inboxpilot.rewrite import RewriteSummaryModel

    m = RewriteSummaryModel.__new__(RewriteSummaryModel)
    m._lm = _StubLM(answer)  # type: ignore[attr-defined]
    m._judge = judge or _KeywordJudge()  # type: ignore[attr-defined]
    m.last_model_raw = ""
    return m


def _store_one_thread(tmp_path, msgs):
    from inboxpilot.store import Store

    store = Store(pathlib.Path(tmp_path) / "d.sqlite")
    store.import_messages(list(msgs))
    return store, store.threads()[0]


# ---------------- RED: the seeded hallucination is refused ----------------

def test_rewrite_engine_refuses_a_seeded_hallucination_and_ships_extractive(tmp_path):
    from inboxpilot.summarise.engine import summarize_thread

    store, thread = _store_one_thread(tmp_path, THREAD)
    model = _summary_model({"sentences": [{"text": SEEDED_HALLUCINATION, "sources": [1]}]})
    row = summarize_thread(store, thread, THREAD, engine="rewrite", model=model)
    assert row["engine"] == "extractive", "a non-entailed sentence must never ship"
    assert "NotEntailed" in str(row["flag"]), row["flag"]
    assert SEEDED_HALLUCINATION not in str(row["summary"])
    assert row["valid"] is False


def test_rewrite_engine_ships_an_entailed_rewrite(tmp_path):
    from inboxpilot.summarise.engine import summarize_thread

    store, thread = _store_one_thread(tmp_path, THREAD)
    text = "Ann says the offsite venue is confirmed for the 14th of August."
    model = _summary_model({"sentences": [{"text": text, "sources": [1]}]})
    row = summarize_thread(store, thread, THREAD, engine="rewrite", model=model)
    assert row["engine"] == "rewrite", row["flag"]
    assert row["summary"] == text
    assert row["flag"] == ""


def test_rewrite_is_an_allowed_default_engine_for_the_three_roles():
    from inboxpilot import config

    assert config.default_summary_engine({"default_summary_engine": "rewrite"}) == "rewrite"
    assert config.default_actions_engine({"default_actions_engine": "rewrite"}) == "rewrite"
    assert config.default_draft_engine({"default_draft_engine": "rewrite"}) == "rewrite"


# ---------------- the deterministic halves ----------------

def test_select_key_sentences_drops_quoted_history_and_numbers_sources():
    from inboxpilot.rewrite import select_key_sentences

    msgs = THREAD + [_mk("<a2@x>", "bo@example.org",
                         "Thanks Ann, I will get the numbers from the team today.\n\n"
                         "On Fri, 10 Jul 2026 Ann wrote:\n> The venue for the offsite is confirmed",
                         date="Fri, 10 Jul 2026 11:00:00 +0000", name="Bo Lee")]
    sel = select_key_sentences(msgs)
    assert [s.number for s in sel] == list(range(1, len(sel) + 1))
    assert sel[0].text.startswith("The venue for the offsite is confirmed")
    assert any("headcount by Friday" in s.text for s in sel), "the deadline sentence is kept"
    assert all(not s.text.startswith(">") for s in sel)
    assert sel[-1].speaker == "Bo Lee"


def test_select_key_sentences_caps_and_keeps_every_lead():
    from inboxpilot.rewrite import MAX_SELECTED, select_key_sentences

    msgs = [_mk(f"<m{i}@x>", f"p{i}@example.org",
                f"Message {i} opens with this lead sentence here. Please send item {i} by Friday. "
                f"The total is {i}00 dollars for this order.",
                date=f"Fri, 10 Jul 2026 {9 + i:02d}:00:00 +0000", name=f"P{i} Q")
            for i in range(5)]
    sel = select_key_sentences(msgs)
    assert len(sel) == MAX_SELECTED
    leads = {s.message_id for s in sel if "opens with this lead" in s.text}
    assert leads == {m.message_id for m in msgs}


def test_assemble_summary_refuses_bad_citations_and_empty_answers():
    from inboxpilot.rewrite import (
        BadCitation,
        NoMaterial,
        NotEntailed,
        assemble_summary,
        select_key_sentences,
    )

    sel = select_key_sentences(THREAD)
    judge = _KeywordJudge()
    with pytest.raises(BadCitation):
        assemble_summary(sel, {"sentences": [{"text": "The venue is confirmed.", "sources": [99]}]},
                         judge)
    with pytest.raises(BadCitation):
        assemble_summary(sel, {"sentences": [{"text": "The venue is confirmed.", "sources": []}]},
                         judge)
    with pytest.raises(NoMaterial):
        assemble_summary(sel, {"sentences": []}, judge)
    with pytest.raises(NotEntailed):
        assemble_summary(sel, {"sentences": [{"text": SEEDED_HALLUCINATION, "sources": [1]}]},
                         judge)
    # one bad sentence refuses the whole rewrite (never a partial, edited summary)
    good = "The venue for the offsite is confirmed."
    with pytest.raises(NotEntailed):
        assemble_summary(sel, {"sentences": [{"text": good, "sources": [1]},
                                             {"text": SEEDED_HALLUCINATION, "sources": [1]}]},
                         judge)
    assert judge.asked[-1][0][0].startswith("Ann Example wrote: "), "premises carry the speaker"


def test_assemble_actions_task_is_verbatim_and_deadline_must_occur_in_the_message():
    from inboxpilot.rewrite import BadCitation, assemble_actions, clean_sentences

    last = THREAD[-1]
    sents = clean_sentences(last.body, min_words=3)
    n = next(i for i, s in enumerate(sents, 1) if "headcount" in s)
    out = assemble_actions(last, sents, {"kind": "reply", "sentence": n, "deadline_phrase": "by Friday"})
    assert out[0]["task"] == sents[n - 1], "the task text is the message's own sentence"
    assert out[0]["deadline"], "a phrase that occurs in the message resolves"
    out = assemble_actions(last, sents, {"kind": "reply", "sentence": n,
                                         "deadline_phrase": "next Tuesday"})
    assert out[0]["deadline"] is None, "a deadline the message never said is dropped"
    assert assemble_actions(last, sents, {"kind": "none", "sentence": 1, "deadline_phrase": None}) == []
    with pytest.raises(BadCitation):
        assemble_actions(last, sents, {"kind": "task", "sentence": 42, "deadline_phrase": None})


def test_actions_model_returns_nothing_when_the_owner_wrote_last():
    from inboxpilot.rewrite import RewriteActionsModel

    m = RewriteActionsModel.__new__(RewriteActionsModel)
    m._lm = _StubLM({"kind": "reply", "sentence": 1, "deadline_phrase": None})  # type: ignore[attr-defined]
    m._judge = None  # type: ignore[attr-defined]
    m.last_model_raw = ""
    msgs = THREAD + [_mk("<o1@x>", OWNER_ADDR, "Thanks Ann, the headcount is twelve people.",
                         date="Fri, 10 Jul 2026 12:00:00 +0000", name="Priya Nair")]
    assert json.loads(m.ask(msgs, OWNER_ADDR)) == {"tool": "extract_actions", "actions": []}
    assert m._lm.calls == [], "no model call when nothing is open"  # type: ignore[attr-defined]


def test_commitment_guard_refuses_new_numbers_dates_and_promises():
    from inboxpilot.rewrite import NewCommitment, assemble_draft, commitment_violation

    thread = "The venue is confirmed for the 14th of August. Send the headcount by Friday?"
    assert commitment_violation("I will send the headcount by Friday.", thread) is None
    assert commitment_violation("I will send it by Monday.", thread) == "monday"
    assert commitment_violation("We can pay $500 for it.", thread) in {"$", "500"}
    assert commitment_violation("I promise it will be done.", thread) == "promise"
    asks = ["Could you send the final headcount by Friday?"]
    with pytest.raises(NewCommitment):
        assemble_draft("Hi Ann,", "Priya", asks,
                       {"points": [{"ask": 1, "text": "I will send 40 names on Monday."}]}, thread)
    draft = assemble_draft("Hi Ann,", "Priya", asks,
                           {"points": [{"ask": 1, "text": "I will send the headcount by Friday."}]},
                           thread)
    assert draft == "Hi Ann,\n\nI will send the headcount by Friday.\n\nPriya"


def test_find_asks_prefers_questions_then_requests():
    from inboxpilot.rewrite import find_asks

    body = ("Hope you are well today. Please share the slides with the team. "
            "Could you confirm the room for Thursday? Lunch will be at noon sharp.")
    assert find_asks(body) == ["Could you confirm the room for Thursday?",
                               "Please share the slides with the team."]


def test_schemas_bound_citations_to_the_offered_sentences():
    from inboxpilot.rewrite import draft_points_schema, slots_schema, summary_rewrite_schema

    s = json.dumps(summary_rewrite_schema(3))
    assert "[1, 2, 3]" in s
    assert json.loads(json.dumps(slots_schema(2)))["properties"]["sentence"]["enum"] == [1, 2]
    assert "[1, 2]" in json.dumps(draft_points_schema(2))


def test_rewrite_engines_load_on_the_demo_store_without_a_model_flag_fallback(tmp_path, monkeypatch):
    """With no weights present the rewrite engines degrade to their baselines
    with a visible flag (fail closed), never crash."""
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.summarise.engine import summary_db

    monkeypatch.setenv("INBOXPILOT_MODEL_DIR", str(tmp_path / "no-models"))
    store = Store(pathlib.Path(tmp_path) / "d.sqlite")
    store.import_messages(parse_mbox(DEMO_MBOX))
    report = summary_db(store.path, engine="rewrite")
    assert report.global_flag, "missing weights must be flagged"
    assert all(r.engine == "extractive" for r in report.threads)


def test_the_cli_offers_the_rewrite_engine_for_the_three_roles():
    from inboxpilot.cli import _build_parser

    parser = _build_parser()
    for cmd in ("summary", "actions", "draft"):
        args = parser.parse_args([cmd, "--engine", "rewrite"])
        assert args.engine == "rewrite", cmd
