"""I161 (issue #161): quote-then-compose — the SLM answer mode constrained to
sentences it selected, every composed sentence required to carry a verified
citation to a selected passage, and every restatement required to stay
entailed by the sentence it claims to restate.

THE RED CONTRACT (the issue's acceptance, recorded failing on the pre-fix
tree in docs/evidence/I161/red.log): an SLM output that contains a sentence
citing NO selected passage must be REFUSED — the whole answer degrades to the
previous safe stage (passages) with a visible reason. The unconstrained path
accepted exactly that seeded output (the committed red.log). The constrained
architecture made the disease structurally impossible (each restated sentence
keeps ITS citation mechanically, and the unchanged citation verifier confirms
it), so the enforcement seam — compose -> citation verifier -> injection
guard -> abstain gate -> the cited-every-sentence floor — is driven directly
with the SAME seeded generation the RED was recorded against: a composed
answer whose second sentence carries no ref must be refused, never trimmed
into display.

The end-to-end flow is driven through the real ask() pipeline with a fake
llama.cpp surface (selection + per-id restatements) and the NLI faithfulness
guard bypassed with a seeded verdict (the guard's own behaviour is proven on
the real pinned model by the slow suite + the bench; these tests exercise
the product machinery, not the model).
Deliberately imports nothing from folderchat at module level.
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

# The seeded generation (the exact shape the RED was recorded against): a
# first sentence citing source 1, a second sentence citing NO passage.
UNCITED_SENTENCE_RAW = (
    "<|query_report_start|>question analysis<|query_report_end|>\n"
    "<|source_analysis_start|>source analysis<|source_analysis_end|>\n"
    "<|answer_start|>"
    "The travel reimbursement limit is $500 per trip."
    "<ref name=\"1\">capped at $500 per trip</ref> "
    "Team-building retreats are also fully reimbursed."
    "<|answer_end|>"
)

GOOD_RESTATEMENT = "The travel reimbursement limit is $500 per trip."
HALLUCINATED_RESTATEMENT = "Team-building retreats are also fully reimbursed."


class _FakeLlama:
    """The llama.cpp surface AnswerEngine touches, serving seeded responses.

    create_completion serves the grammar-constrained step-1 selection (the
    fixed seeded selection). The low-level generate loop serves the step-2
    restatements, one per selected id, from a queue.
    """

    def __init__(self, selection: str = "[1]",
                 restatements: list[str] | None = None) -> None:
        self._selection = selection
        self._restatements = list(restatements or [GOOD_RESTATEMENT])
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
        if not self._restatements:
            raise AssertionError("the fake ran out of seeded restatements")
        text = self._restatements.pop(0)
        yield from (text + "\n").encode("utf-8")


def _engine_with(fake: _FakeLlama):
    from folderchat.answer import AnswerEngine

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    engine = AnswerEngine(manifest, model_path="/nonexistent-answer-model.gguf")
    engine._llm = fake  # noqa: SLF001 — the seeded-generation seam; load() then no-ops
    return engine


def _bypass_nli(monkeypatch, verdict: bool) -> None:
    """Seed the faithfulness guard's verdict (its real-model behaviour is
    proven by the slow suite; these tests exercise the product machinery."""
    import folderchat.nli as nli

    monkeypatch.setattr(nli, "_BYPASS", True)
    monkeypatch.setitem(nli._CACHED, "verdict", verdict)  # noqa: SLF001


def _included() -> list[dict]:
    return [
        {"source_id": 1, "text": PASSAGES[0]["text"], "file": PASSAGES[0]["file"],
         "page": PASSAGES[0]["page"], "heading": PASSAGES[0]["heading"], "piece": ""},
        {"source_id": 2, "text": PASSAGES[1]["text"], "file": PASSAGES[1]["file"],
         "page": PASSAGES[1]["page"], "heading": PASSAGES[1]["heading"], "piece": ""},
    ]


# ------------------------------------------------- THE issue-#161 RED contract
def test_seeded_sentence_citing_no_selected_passage_is_refused():
    """The RED contract, at the constrained flow's own post-generation seam
    (the exact seeded generation the pre-fix tree accepted — see
    docs/evidence/I161/red.log): a composed answer containing a sentence that
    cites no selected passage must be REFUSED in full, never trimmed into
    display, degrading to the closest passages with the reason."""
    from folderchat.answer import uncited_sentences

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    from folderchat.answer import AnswerEngine

    engine = AnswerEngine(manifest, model_path="/nonexistent-answer-model.gguf")
    result = engine._finalize_composed(UNCITED_SENTENCE_RAW, PASSAGES, _included())
    assert result.not_found, (
        "the constrained answer mode must REFUSE an output containing a sentence "
        "that cites no selected passage; the unconstrained path accepted it: "
        f"answer_text={result.answer_text!r}")
    assert result.not_found_reason == "uncited_sentence", (
        f"the refusal must be the cited-every-sentence floor, got {result.not_found_reason!r}")
    assert not result.answer_text, "a refused answer must not display composed text"
    assert result.closest_passages, "the refusal must degrade to the closest passages"
    assert uncited_sentences("Claim one. [1] Claim two.") == ["Claim two."]


# --------------------------------------------------- the end-to-end flow
def test_fully_cited_restatement_is_accepted_with_its_citation(monkeypatch):
    """The happy path end to end: selection -> per-id restatement -> the
    faithfulness guard -> the mechanical citation -> the UNCHANGED pipeline
    (verifier -> guard -> abstain gate) -> display with the quote cited."""
    from folderchat.answer import uncited_sentences

    _bypass_nli(monkeypatch, True)
    fake = _FakeLlama(selection="[1]", restatements=[GOOD_RESTATEMENT])
    engine = _engine_with(fake)
    result = engine.ask("What is the travel reimbursement limit?", PASSAGES)
    assert not result.not_found, f"a faithful restatement must be accepted: {result.not_found_reason}"
    assert result.selected_sentence_ids == [1]
    assert "$500" in result.answer_text and "[1]" in result.answer_text
    assert result.citations and result.citations[0]["file"] == "travel_policy_2026.md"
    assert result.citations[0]["quote"] == "Reimbursement for travel expenses is capped at $500 per trip."
    assert uncited_sentences(result.answer_text) == []
    assert result.latency_ttft_s is not None and result.latency_full_s is not None


def test_all_restatements_dropped_ships_the_verbatim_selection(monkeypatch):
    """The rework's contract (the CI A07 lesson, issue #161): a valid
    selection is never lost to restatement failure. When EVERY restatement is
    dropped — unfaithful OR unusable — the SELECTED sentences themselves ship
    verbatim with their mechanical citations through the UNCHANGED pipeline:
    grounded by construction (the quote IS the selected sentence), never
    fabricated, the dropped invention never displayed, the floor recorded
    in the diagnostics — never silent. The honest 'none' abstain is untouched."""
    from folderchat.answer import uncited_sentences

    _bypass_nli(monkeypatch, False)
    fake = _FakeLlama(selection="[1, 2]", restatements=[HALLUCINATED_RESTATEMENT, ""])
    engine = _engine_with(fake)
    result = engine.ask("What is the travel reimbursement limit?", PASSAGES)
    assert not result.not_found, (
        "a valid selection must never degrade to not-found because its "
        f"restatements failed: {result.not_found_reason}")
    assert result.dropped_restatements == 2
    assert result.restatement_floor_used, "the verbatim floor must be recorded, never silent"
    assert HALLUCINATED_RESTATEMENT.split(".")[0] not in result.answer_text, (
        "the dropped invention must never reach display")
    assert "$500" in result.answer_text and "$95" not in result.answer_text
    assert "[1]" in result.answer_text, "every shipped sentence keeps its mechanical citation"
    assert uncited_sentences(result.answer_text) == []
    assert result.citations and result.citations[0]["file"] == "travel_policy_2026.md"
    assert result.citations[0]["quote"] == "Reimbursement for travel expenses is capped at $500 per trip."


def test_unfaithful_restatement_is_refused_as_an_invention(monkeypatch):
    """A restatement that leaves its source sentence's meaning is an
    invention and must never be displayed (the measured probe case); the
    rework: the SELECTED sentence ships verbatim instead — the invention is
    refused, the grounded quote is not lost with it."""
    _bypass_nli(monkeypatch, False)
    fake = _FakeLlama(selection="[1]", restatements=[HALLUCINATED_RESTATEMENT])
    engine = _engine_with(fake)
    result = engine.ask("What is the travel reimbursement limit?", PASSAGES)
    assert not result.not_found, (
        f"the verbatim floor must keep the answer: {result.not_found_reason}")
    assert HALLUCINATED_RESTATEMENT.split(".")[0] not in result.answer_text
    assert result.restatement_floor_used and result.dropped_restatements == 1
    assert "$500" in result.answer_text and "[1]" in result.answer_text
    assert result.citations and result.citations[0]["source_id"] == 1


def test_invalid_restatement_is_dropped(monkeypatch):
    """A restatement failing the product's own bounds (no terminal
    punctuation, control tokens, over-length) is dropped; the id never
    reaches display as a restatement — the rework: the selected sentence
    ships verbatim instead (the invalid text never displayed)."""
    _bypass_nli(monkeypatch, True)
    fake = _FakeLlama(selection="[1]", restatements=["no terminal punctuation here"])
    engine = _engine_with(fake)
    result = engine.ask("What is the travel reimbursement limit?", PASSAGES)
    assert not result.not_found, (
        f"the verbatim floor must keep the answer: {result.not_found_reason}")
    assert "no terminal punctuation here" not in result.answer_text
    assert result.restatement_floor_used and result.dropped_restatements == 1
    assert "$500" in result.answer_text and "[1]" in result.answer_text
    assert result.citations and result.citations[0]["source_id"] == 1


def test_selection_none_is_the_honest_not_found(monkeypatch):
    """'none' (the grammar's abstain word) must refuse to answer with the
    closest passages when NOTHING in the offered sentences shares a question
    term — the honest not-found path, never a guess. (The measured cascade:
    a 'none' on a question the deterministic rank CAN answer falls back to
    the rank — see the next test.)"""
    _bypass_nli(monkeypatch, True)
    fake = _FakeLlama(selection="none", restatements=[])
    engine = _engine_with(fake)
    result = engine.ask("What is the CEO's favourite colour?", PASSAGES)
    assert result.not_found and result.not_found_reason == "selection_none"
    assert not result.answer_text and not result.citations
    assert result.closest_passages, "the honest abstain must still show the closest passages"
    assert result.selected_sentence_ids == []


def test_selection_none_falls_back_to_the_extractive_floor(monkeypatch):
    """The measured cascade (the probe: the model's id selection is positional
    noise, 'none' included): a 'none' on a question the deterministic
    extractive rank CAN answer falls back to the rank's top sentences — the
    previous safe stage, recorded in the selection diagnostics, never silent."""
    _bypass_nli(monkeypatch, True)
    fake = _FakeLlama(selection="none", restatements=[GOOD_RESTATEMENT])
    engine = _engine_with(fake)
    result = engine.ask("What is the travel reimbursement limit?", PASSAGES)
    assert not result.not_found, (
        f"the extractive floor must rescue the answerable question: {result.not_found_reason}")
    assert result.selected_sentence_ids == [1], "the floor selects the overlapping sentence"
    assert "extractive_floor" in result.selection_raw, (
        f"the fallback must be recorded: {result.selection_raw!r}")
    assert "$500" in result.answer_text and "[1]" in result.answer_text


def test_selection_invalid_with_no_overlap_fails_closed(monkeypatch):
    """An unparseable selection on a question with NO extractive overlap (the
    floor cannot rescue) fails closed with the reason."""
    _bypass_nli(monkeypatch, True)
    fake = _FakeLlama(selection="[999]", restatements=[])
    engine = _engine_with(fake)
    result = engine.ask("What is the CEO's favourite colour?", PASSAGES)
    assert result.not_found and result.not_found_reason == "selection_invalid"
    assert result.closest_passages and not result.citations


def test_restatement_control_tokens_never_reach_the_composition(monkeypatch):
    """A restatement carrying ref tags or special tokens is sanitized before
    composition: the model can never fabricate a citation marker."""
    _bypass_nli(monkeypatch, True)
    fake = _FakeLlama(
        selection="[1]",
        restatements=["The limit is $500 per trip.<ref name=\"2\">fake</ref>"])
    engine = _engine_with(fake)
    result = engine.ask("What is the travel reimbursement limit?", PASSAGES)
    assert not result.not_found
    assert "fake" not in result.answer_text and "<ref" not in result.answer_text
    assert result.citations and result.citations[0]["source_id"] == 1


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
    assert '","' in g  # the separator literal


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
