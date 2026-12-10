"""I161 (issue #161): quote-then-compose — the SLM answer mode constrained to
sentences it selected, with every composed sentence required to carry a verified
citation to a selected passage.

RED target (the issue's acceptance): a seeded SLM output that contains a
sentence citing NO selected passage must be REFUSED — the answer degrades to
the previous safe stage (passages) with a visible reason. Before the
constrained path exists, the unconstrained pipeline accepts such an output
(today only the *citations* are verified; a sentence that carries none at all
survives in the displayed answer whenever some other sentence verifies).

The engine's real pipeline is driven end to end (assemble -> generate ->
parse -> citation verifier -> injection guard -> abstain gate) with a fake
llama.cpp surface that serves seeded generations: no model is loaded, the
post-generation machinery is the real product code (the S3 pattern —
`tests/unit/test_injection_guard.py` unit-tests the pipeline the same way).
Deliberately imports nothing from folderchat at module level: at RED time the
test must fail per-test on the missing behaviour, not die at collection.
"""
from __future__ import annotations

import json
import pathlib

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
MANIFEST = PROJECT_ROOT / "scripts" / "model_manifest.json"

PASSAGES = [
    {"text": "Reimbursement for travel expenses is capped at $500 per trip.",
     "file": "travel_policy_2026.md", "page": 1, "heading": "Travel"},
    {"text": "The standard domestic per diem is $65 per day.",
     "file": "per_diem.pdf", "page": 2, "heading": "Per diem"},
]

# The seeded generation: sentence A is properly cited (its quote verifies
# against source 1); sentence B cites NO passage at all. In the constrained
# answer mode every composed sentence must carry a citation to a selected
# passage — sentence B must get the whole answer refused.
UNCITED_SENTENCE_RAW = (
    "<|query_report_start|>question analysis<|query_report_end|>\n"
    "<|source_analysis_start|>source analysis<|source_analysis_end|>\n"
    "<|answer_start|>"
    "The travel reimbursement limit is $500 per trip."
    "<ref name=\"1\">capped at $500 per trip</ref> "
    "Team-building retreats are also fully reimbursed."
    "<|answer_end|>"
)


class _FakeLlama:
    """The llama.cpp surface AnswerEngine touches, serving seeded generations.

    The constrained mode's step 1 (the grammar-constrained selection) asks
    through create_completion; it always answers with a valid selection of
    sentence id 1 (the $500 sentence) — the same answer whether or not the
    constrained mode exists yet. The legacy free path and the constrained
    mode's step 2 (the native composition) stream through the low-level
    generate loop, which serves the seeded composition generation.
    """

    def __init__(self, generation: str, selection: str = "[1]") -> None:
        self._generation = generation
        self._selection = selection
        self.create_completion_calls: list[dict] = []

    # ---- tokenizer surface -------------------------------------------------
    def n_ctx(self) -> int:
        return 4096

    def tokenize(self, data: bytes, add_bos: bool = True, special: bool = False) -> list[int]:
        return list(data)

    def detokenize(self, tokens: list[int], prev_tokens: list[int] | None = None,
                   special: bool = False) -> bytes:
        return bytes(tokens)

    # ---- generation surface ------------------------------------------------
    def create_completion(self, *args: object, **kwargs: object) -> dict:
        self.create_completion_calls.append(dict(_recorded=kwargs))
        return {"choices": [{"text": self._selection}]}

    def generate(self, prompt: list[int], **kwargs: object):
        yield from self._generation.encode("utf-8")


def _engine_with(fake: _FakeLlama):
    from folderchat.answer import AnswerEngine

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    engine = AnswerEngine(manifest, model_path="/nonexistent-answer-model.gguf")
    engine._llm = fake  # noqa: SLF001 — the seeded-generation seam; load() then no-ops
    return engine


def test_seeded_sentence_citing_no_selected_passage_is_refused():
    """THE issue-#161 RED: an SLM output whose sentence cites no selected
    passage must be refused — the whole answer degrades to passages with a
    visible reason; an uncited sentence must never survive into a displayed
    answer of the constrained mode."""
    fake = _FakeLlama(UNCITED_SENTENCE_RAW)
    engine = _engine_with(fake)
    result = engine.ask("What is the travel reimbursement limit?", PASSAGES)
    assert result.not_found, (
        "the constrained answer mode must REFUSE an output containing a sentence "
        "that cites no selected passage; the unconstrained path accepted it: "
        f"answer_text={result.answer_text!r}")
    assert result.not_found_reason == "uncited_sentence", (
        "the refusal must be the constrained mode's selection-consistency refusal, "
        f"got {result.not_found_reason!r}")
    assert not result.answer_text, "a refused answer must not display composed text"
    assert result.closest_passages, "the refusal must degrade to the closest passages"


# The happy path: a fully-cited single-sentence composition over the selected
# sentence is accepted, its citation kept, and every displayed sentence cited.
CITED_RAW = (
    "<|query_report_start|>question analysis<|query_report_end|>\n"
    "<|source_analysis_start|>source analysis<|source_analysis_end|>\n"
    "<|answer_start|>"
    "The travel reimbursement limit is $500 per trip."
    "<ref name=\"1\">capped at $500 per trip</ref><|answer_end|>"
)


def test_fully_cited_composition_is_accepted_with_its_citation():
    from folderchat.answer import uncited_sentences

    fake = _FakeLlama(CITED_RAW, selection="[1]")
    engine = _engine_with(fake)
    result = engine.ask("What is the travel reimbursement limit?", PASSAGES)
    assert not result.not_found, f"a fully-cited composition must be accepted: {result.not_found_reason}"
    assert result.selected_sentence_ids == [1]
    assert "$500" in result.answer_text and "[1]" in result.answer_text
    assert result.citations and result.citations[0]["file"] == "travel_policy_2026.md"
    assert result.citations[0]["quote"] == "capped at $500 per trip"
    assert uncited_sentences(result.answer_text) == [], \
        "an accepted constrained answer must have no uncited sentence"


def test_selection_none_is_the_honest_not_found():
    """'none' (the grammar's abstain word) must refuse to answer with the
    closest passages — the honest not-found path, never a guess."""
    fake = _FakeLlama(CITED_RAW, selection="none")
    engine = _engine_with(fake)
    result = engine.ask("What is the CEO's favourite colour?", PASSAGES)
    assert result.not_found and result.not_found_reason == "selection_none"
    assert not result.answer_text and not result.citations
    assert result.closest_passages, "the honest abstain must still show the closest passages"
    assert result.selected_sentence_ids == []


def test_selection_invalid_fails_closed():
    """An unparseable selection (impossible under the grammar, but the parse
    must still fail closed) refuses the answer with the reason."""
    fake = _FakeLlama(CITED_RAW, selection="[999]")
    engine = _engine_with(fake)
    result = engine.ask("What is the travel reimbursement limit?", PASSAGES)
    assert result.not_found and result.not_found_reason == "selection_invalid"
    assert result.closest_passages and not result.citations


def test_selection_composes_only_from_the_selected_sentences():
    """The composition step must see ONLY the selected sentences as sources:
    selecting sentence 2 (the per-diem sentence) makes a citation quoting the
    travel sentence unverifiable — the verifier drops it and the abstain gate
    refuses (the existing guards, unchanged, doing their job)."""
    fake = _FakeLlama(CITED_RAW, selection="[2]")
    engine = _engine_with(fake)
    result = engine.ask("What is the travel reimbursement limit?", PASSAGES)
    assert result.not_found, "a quote from a NON-selected sentence must not verify"
    assert result.not_found_reason == "abstain_gate"


# ------------------------------------------------------------- pure helpers
def test_parse_selection_shapes():
    from folderchat.answer import parse_selection

    valid = [1, 2, 3]
    assert parse_selection("[1]", valid) == [1]
    assert parse_selection("[1, 2]", valid) == [1, 2]
    assert parse_selection("[3, 1, 3]", valid) == [3, 1]  # dedupe, model's order
    assert parse_selection("[]", valid) == []
    assert parse_selection("none", valid) == []
    assert parse_selection("none.\n", valid) == []
    assert parse_selection("[1", valid) is None
    assert parse_selection("[4]", valid) is None  # not an offered id
    assert parse_selection("garbage", valid) is None
    assert parse_selection("", valid) is None


def test_selection_grammar_offers_only_the_ids_and_none():
    from folderchat.answer import selection_grammar

    g = selection_grammar([1, 2, 5])
    assert 'root ::= "none" | arr' in g
    assert '"5"' in g and '"3"' not in g
    assert '[","]' not in g and '","' in g  # the separator literal


def test_uncited_sentences_shapes():
    from folderchat.answer import uncited_sentences

    # the display convention: a marker cites only the claim it FOLLOWS
    assert uncited_sentences("Claim one. [1] Claim two. [2]") == []
    assert uncited_sentences("Claim one. [1] Claim two.") == ["Claim two."]
    assert uncited_sentences("Claim one. Claim two. [1] Claim three.") == ["Claim one.", "Claim three."]
    assert uncited_sentences("Attached marker.[1] Next sentence.") == ["Next sentence."]
    assert uncited_sentences("Multi ref claim. [1] [2] Tail.") == ["Tail."]
    assert uncited_sentences("") == []
    assert uncited_sentences("No markers at all. Second.") == ["No markers at all.", "Second."]
