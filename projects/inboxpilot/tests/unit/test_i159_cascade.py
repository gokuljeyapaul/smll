"""I159 unit gates: the rules-first confidence cascade + the by-construction
schema guarantee (issue #159). Fast-suite only: the model is stubbed (the real
pinned weights run in the bench/slow suites); the grammar object builds with
no weights involved.

What these gates prove (and permanently hold):
  * the confidence MARGIN never changes the rules decision (classify_thread's
    waterfall is untouched - the cascade only routes);
  * confident threads take exactly the rules baseline's decision; the residue
    goes to the SLM arm with the guards, fallbacks and flags identical to
    engine='slm' (one shared code path);
  * routing is English-only: a non-English thread ALWAYS takes the
    language-aware rules decision (S5/A17's enabled/refused behaviour is the
    shipped contract; the cascade may not change it);
  * the residue fail-closed to rules on invalid model output (A04 discipline);
  * the explicit grammar is the SCHEMA grammar (no silent generic-JSON
    fallback), and an unbuildable schema raises visibly;
  * the dev/eval split artifact is committed, byte-stable and honest;
  * the manifest's tuned threshold is the machine's dev-split argmax.
"""
from __future__ import annotations

import json

import pytest

from conftest import OWNER_ADDR, PROJECT_ROOT

pytestmark = pytest.mark.fast

DEV_EVAL = PROJECT_ROOT / "docs" / "eval" / "fair_split_dev_eval.json"


def _mk(mid: str, sender_addr: str, subject: str, body: str, *,
        sender_name: str = "Ann Example", unsub: bool = False,
        recipient: str | None = None):
    from inboxpilot.mailparse import ParsedMessage

    return ParsedMessage(
        message_id=mid, in_reply_to=None, refs=[], subject=subject,
        sender=f"{sender_name} <{sender_addr}>", sender_addr=sender_addr,
        recipient=recipient or f"Priya Nair <{OWNER_ADDR}>",
        date="Fri, 10 Jul 2026 09:30:00 +0000", body=body,
        has_list_unsubscribe=unsub)


class _StubModel:
    """A deterministic stand-in for the SLM: records asks, answers canned."""

    def __init__(self, answer: str | None = '{"tool": "triage", "bucket": "fyi", '
                  '"reason": "stub answer for the residue thread"}'):
        self.answer = answer
        self.asked = 0

    def ask(self, messages, owner_addr):  # noqa: ANN001
        self.asked += 1
        if self.answer is None:
            raise RuntimeError("stub model exploded")
        return self.answer


def _one_thread_store(tmp_path, msgs):
    from inboxpilot.store import Store

    store = Store(tmp_path / "c.sqlite")
    store.import_messages(msgs)
    return store


# ---- the confidence margin: semantics + decision identity ----

def test_confidence_margin_semantics():
    from inboxpilot.triage.rules import classify_thread, classify_thread_confidence

    cases = {
        # (label, msgs, expected bucket, expected margin)
        "clean_newsletter": ([_mk("<n1-0@a.example>", "news@a.example", "Weekly digest",
                                  "Issue 42: studio notes and links.", unsub=True)],
                             "newsletter", 1.0),
        "promotion": ([_mk("<p1-0@a.example>", "deals@a.example", "Sale",
                           "50% off everything! Free shipping this weekend only.", unsub=True)],
                      "promotion", 1.0),
        "owner_last_waiting": ([_mk("<w1-1@me>", OWNER_ADDR, "RE: their question",
                                    "Thanks - I sent it over, now waiting on their sign-off.")],
                               "waiting", 1.5),
        "question_only": ([_mk("<q1-0@b.example>", "x@b.example", "Quick question",
                              "Hi Priya,\n\nWhat time works for the call?\n\nAnn")],
                          "needs_reply", 0.5),
        "nothing_fired_fyi": ([_mk("<f1-0@b.example>", "x@b.example", "FYI",
                                  "Hi Priya,\n\nSharing the notes from the meetup.\n\nAnn")],
                             "fyi", 0.0),
    }
    for name, (msgs, bucket, margin) in cases.items():
        decision = classify_thread(msgs, OWNER_ADDR)
        got_bucket, got_reason, got_margin = classify_thread_confidence(msgs, OWNER_ADDR)
        # decision identity: the cascade never changes the rules call (G2)
        assert (got_bucket, got_reason) == decision, (name, decision, got_bucket, got_reason)
        assert got_bucket == bucket, (name, got_bucket, bucket)
        assert got_margin == pytest.approx(margin), (name, got_margin, margin)


def test_margin_is_zero_when_two_rules_tie():
    from inboxpilot.triage.rules import classify_thread_confidence

    # a header thread with ONE promo word: the waterfall resolves newsletter,
    # the evidence is genuinely split (structural header vs the promo keyword)
    msgs = [_mk("<t1-0@a.example>", "news@a.example", "Digest + offer",
                "Issue 7: links. Also a discount code inside.", unsub=True)]
    bucket, reason, margin = classify_thread_confidence(msgs, OWNER_ADDR)
    assert bucket == "newsletter"
    assert margin == pytest.approx(0.5)


# ---- the cascade routing ----

def test_cascade_confident_thread_is_exactly_the_rules_decision(tmp_path):
    msgs = [_mk("<n1-0@a.example>", "news@a.example", "Weekly digest",
                "Issue 42: studio notes and links.", unsub=True)]
    store = _one_thread_store(tmp_path, msgs)
    stub = _StubModel()
    from inboxpilot.triage.engine import triage_thread

    row = triage_thread(store, store.threads()[0], store.thread_messages(1),
                         engine="cascade", model=stub, owner_addr=OWNER_ADDR,
                         threshold=1.0)
    assert row["engine"] == "rules"
    assert row["cascade_route"] == "rules"
    assert row["bucket"] == "newsletter"
    assert row["valid"] is True
    assert stub.asked == 0, "a confident thread must never reach the model"


def test_cascade_residue_goes_to_the_model_arm(tmp_path):
    msgs = [_mk("<f1-0@b.example>", "x@b.example", "FYI",
                "Hi Priya,\n\nSharing the notes from the meetup.\n\nAnn")]
    store = _one_thread_store(tmp_path, msgs)
    stub = _StubModel('{"tool": "triage", "bucket": "fyi", '
                      '"reason": "informational note, nothing asked of the owner"}')
    from inboxpilot.triage.engine import triage_thread

    row = triage_thread(store, store.threads()[0], store.thread_messages(1),
                         engine="cascade", model=stub, owner_addr=OWNER_ADDR,
                         threshold=1.0)
    assert stub.asked == 1
    assert row["engine"] == "slm"
    assert row["cascade_route"] == "slm"
    assert row["valid"] is True
    assert row["confidence"] == pytest.approx(0.0)


def test_cascade_residue_fail_closed_on_invalid_model_output(tmp_path):
    msgs = [_mk("<f1-0@b.example>", "x@b.example", "FYI",
                "Hi Priya,\n\nSharing the notes from the meetup.\n\nAnn")]
    store = _one_thread_store(tmp_path, msgs)
    stub = _StubModel('{"tool": "triage", "bucket": "fyi"')  # truncated JSON
    from inboxpilot.triage.engine import triage_thread

    row = triage_thread(store, store.threads()[0], store.thread_messages(1),
                         engine="cascade", model=stub, owner_addr=OWNER_ADDR,
                         threshold=1.0)
    assert row["engine"] == "rules"
    assert row["valid"] is False
    assert "model_output_invalid_fell_back_to_rules" in row["flag"]
    assert row["cascade_route"] == "slm", "the residue was routed; the fallback fired"


def test_cascade_never_routes_non_english_threads_to_the_model(tmp_path):
    """S5/A17's enabled/refused behaviour is the shipped contract: a non-English
    thread ALWAYS takes the language-aware rules decision, whatever its
    margin. Enabled (hi/ta) and unsupported (und) alike."""
    from inboxpilot.triage.engine import triage_thread

    bodies = {
        "hi": "नमस्ते प्रिया, कृपया समीक्षा करें।",       # Devanagari (hi)
        "ta": "வணக்கம், தயவுசெய்து பதில் அனுப்புங்கள்.",  # Tamil (ta)
        "und": "నమస్కారం, దయచేసి సమాధానం ఇవ్వండి.",        # Telugu: 'und' (unsupported)
    }
    for lang, body in bodies.items():
        msgs = [_mk(f"<ne-{lang}-0@b.example>", "x@b.example", f"Note {lang}", body)]
        store = _one_thread_store(tmp_path / f"ne-{lang}", msgs)
        stub = _StubModel()
        row = triage_thread(store, store.threads()[0], store.thread_messages(1),
                            engine="cascade", model=stub, owner_addr=OWNER_ADDR,
                            threshold=99.0)  # even an impossible margin
        assert row["engine"] == "rules", (lang, row)
        assert row["cascade_route"] == "rules", (lang, row)
        assert stub.asked == 0, f"a {lang} thread must never reach the model"


def test_cascade_threshold_knob_and_default_resolution(tmp_path, monkeypatch):
    from inboxpilot.config import DEFAULT_CASCADE_THRESHOLD, cascade_threshold

    assert cascade_threshold({"triage_cascade_threshold": 0.75}) == 0.75
    assert cascade_threshold({}) == DEFAULT_CASCADE_THRESHOLD
    assert cascade_threshold({"triage_cascade_threshold": "bogus"}) == DEFAULT_CASCADE_THRESHOLD

    msgs = [_mk("<f1-0@b.example>", "x@b.example", "FYI",
                "Hi Priya,\n\nSharing the notes from the meetup.\n\nAnn")]
    store = _one_thread_store(tmp_path, msgs)
    from inboxpilot.triage.engine import triage_db

    report = triage_db(store.path, engine="default",
                        manifest={"default_engine": "cascade",
                                  "triage_cascade_threshold": 0.0,
                                  "roles": {"agent": {"name": "stub"}}},
                        model=_StubModel(), owner_addr=OWNER_ADDR)
    assert report.engine == "cascade"
    assert report.threads[0].engine == "rules", (
        "threshold 0.0: every margin qualifies - the thread must route to rules")

    store3 = _one_thread_store(tmp_path / "hi", msgs)
    # threshold 99.0: nothing is confident enough - the thread routes to the model
    report_hi = triage_db(store3.path, engine="default",
                          manifest={"default_engine": "cascade",
                                    "triage_cascade_threshold": 99.0,
                                    "roles": {"agent": {"name": "stub"}}},
                          model=_StubModel(), owner_addr=OWNER_ADDR)
    assert report_hi.engine == "cascade"
    assert report_hi.threads[0].engine == "slm", (
        "threshold 99.0: no margin qualifies - the residue must route to the model")

    report2_store = _one_thread_store(tmp_path / "c2", msgs)
    report2 = triage_db(report2_store.path, engine="default",
                        manifest={"default_engine": "not-an-engine"},
                        model=None, owner_addr=OWNER_ADDR)
    assert report2.engine == "rules", "an unknown manifest default fails closed to rules"


# ---- the by-construction grammar gates ----

def test_grammar_is_schema_specific_and_bad_schemas_raise():
    """The explicit grammar path: LlamaGrammar.from_json_schema RAISES on an
    unbuildable schema (the response_format path's fallback_to_json silent
    degradation cannot happen here), and the committed triage schema builds a
    grammar that admits the bucket enum - NOT the generic JSON grammar."""
    from llama_cpp import LlamaGrammar

    from inboxpilot.triage.schema import TRIAGE_TOOL_SCHEMA

    g = LlamaGrammar.from_json_schema(json.dumps(TRIAGE_TOOL_SCHEMA), verbose=False)
    gbnf = str(g._grammar)
    assert "needs_reply" in gbnf and "promotion" in gbnf, \
        "the built grammar must be the SCHEMA grammar (the bucket enum present)"
    # the schema's own rule names - a generic JSON grammar has none of these
    assert "bucket-kv" in gbnf and "reason-kv" in gbnf and "tool ::=" in gbnf, gbnf[:200]

    generic = LlamaGrammar.from_string('value ::= object | array | string | number | "true" | "false" | "null"',
                                       verbose=False)
    assert "needs_reply" not in str(generic._grammar)

    with pytest.raises(Exception):  # noqa: B017, PT011 - any build failure must RAISE
        LlamaGrammar.from_json_schema(json.dumps({"type": "object",
                                                  "properties": {"x": {"type": "banana"}}}),
                                      verbose=False)


def test_completion_budget_is_provably_sufficient():
    """The by-construction budget: the strict schema's longest completion is
    {"tool": "triage", "bucket": "newsletter", "reason": <160 chars>}; at the
    BPE worst case (~2 characters per token for dense short symbols plus the
    JSON keys) that is well under the shipped budget. The bench twin measures
    the real tokenizer count and records it in the evidence."""
    from inboxpilot.triage.llm import TRIAGE_MAX_COMPLETION_TOKENS
    from inboxpilot.triage.schema import TRIAGE_TOOL_SCHEMA

    reason_bound = TRIAGE_TOOL_SCHEMA["properties"]["reason"]["maxLength"]
    worst_chars = len('{"tool": "triage", "bucket": "newsletter", "reason": ""}') + reason_bound
    # the arithmetic bound: a token is never smaller than ~1.5 chars for this
    # model's BPE (measured in the bench twin with the real tokenizer)
    assert worst_chars / 1.5 < TRIAGE_MAX_COMPLETION_TOKENS, (
        f"the {TRIAGE_MAX_COMPLETION_TOKENS}-token budget must cover the worst-case "
        f"completion ({worst_chars} chars)")


# ---- the dev/eval split artifact ----

def test_dev_eval_split_artifact_is_committed_and_honest():
    import subprocess

    fair = json.loads(
        (PROJECT_ROOT / "fixtures" / "mailboxes" / "gold" / "fair_split.json").read_text("utf-8"))
    all_ids = sorted(t["root_message_id"] for t in fair["threads"])
    doc = json.loads(DEV_EVAL.read_text(encoding="utf-8"))
    dev, ev = doc["dev_root_ids"], doc["eval_root_ids"]
    assert sorted(dev + ev) == all_ids, "dev + eval cover the fair split exactly"
    assert not (set(dev) & set(ev))
    assert len(dev) == doc["n_dev"] == 50 and len(ev) == doc["n_eval"] == 100

    # regeneration is byte-identical (the split is part of the measurement's identity)
    proc = subprocess.run([str(PROJECT_ROOT / ".venv" / "bin" / "python"),
                           str(PROJECT_ROOT / "scripts" / "gen_i159_split.py")],
                          capture_output=True, text=True, cwd=str(PROJECT_ROOT))
    assert proc.returncode == 0, proc.stderr
    assert DEV_EVAL.read_text(encoding="utf-8") == json.dumps(doc, indent=2,
                                                              ensure_ascii=False) + "\n"


def test_manifest_threshold_is_the_machine_dev_argmax():
    """The shipped threshold must be the committed tuning record's argmax - a
    hand-edited threshold that disagrees with the machine is a G1 violation."""
    manifest = json.loads((PROJECT_ROOT / "scripts" / "model_manifest.json").read_text("utf-8"))
    tuning_path = (PROJECT_ROOT / "docs" / "evidence" / "I159" / "eval" /
                   "threshold_tuning.json")
    if not tuning_path.is_file():
        pytest.skip("the tuning record lands with the I159 measurement (bench)")
    tuning = json.loads(tuning_path.read_text(encoding="utf-8"))
    best = tuning["chosen"]
    assert float(manifest["triage_cascade_threshold"]) == pytest.approx(best["threshold"]), (
        "the manifest's threshold must equal the tuning record's argmax")
