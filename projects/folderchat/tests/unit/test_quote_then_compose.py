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

    def __init__(self, generation: str) -> None:
        self._generation = generation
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
        return {"choices": [{"text": "[1]"}]}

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
